# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Several feeders to a bus that must stay on: can they fail together?

The simulation takes the outages of two feeders as independent. In one trench or on one board they are not, and no
survey says how often a fault there stops both. So a goal that is reached is judged once more with such feeders as a
single one, the worst of them: the most a shared cause can do. If the goal is then missed, it is not decided, unless the
user has stated that they share neither (GK A2, 25 December 2026).
"""

from __future__ import annotations

import numpy as np

__all__ = [
    "KEY",
    "SHARED_COL",
    "answer_together",
    "as_one",
    "groups",
    "held",
    "in_doubt",
    "partners",
    "stated_apart",
]

#: On a link: "yes" or "no", whether it shares a trench or a board with another feeder of the same loads. Empty: not known.
SHARED_COL = "shares_feeder_route"
#: The ``cause`` of a verdict held back.
KEY = "feeders_together"


def shared(n, link: str) -> str:
    """What is stated at ``link``: "yes", "no" or ""."""
    if SHARED_COL not in n.links.columns:
        return ""
    said = str(n.links.at[link, SHARED_COL]).strip().lower()
    return said if said in ("yes", "no") else ""


def groups(rows: list[dict]) -> list[tuple[str, ...]]:
    """The feeders of each must-stay-on pocket that has several (``critical_feeders``' rows): those that carry something."""
    found: dict[tuple, list[str]] = {}
    for r in rows:
        carries = not r.get("dead") and r["model"] != "no_capacity"
        if carries and r["name"] in r["feeders"]:
            found.setdefault(tuple(r["pocket_buses"]), []).append(r["name"])
    return sorted(tuple(sorted(set(f))) for f in found.values() if len(set(f)) > 1)


def in_doubt(n, rows: list[dict]) -> dict[tuple[str, ...], str]:
    """``{feeders: "yes" or ""}`` of the groups that may fail together. A "no" at one of two feeders speaks for both; of
    more, all but one have to say it."""
    out = {}
    for group in groups(rows):
        said = [shared(n, f) for f in group]
        if "yes" in said:
            out[group] = "yes"
        elif said.count("no") < len(group) - 1:
            out[group] = ""
    return out


def stated_apart(n, rows: list[dict]) -> str | None:
    """What a result says where the user has stated that the feeders share neither: it rests on that."""
    from services.adequacy.rare_outages import quoted

    doubt = in_doubt(n, rows)
    apart = [quoted(g) for g in groups(rows) if g not in doubt]
    if not apart:
        return None
    return (
        f"Entered: {'; '.join(apart)} share no trench and no board, so they are counted as failing independently of each "
        "other."
    )


def as_one(n, doubt):
    """``n`` with each group of ``doubt`` as one feeder that carries what all of them carried. It is out as often as the
    worst of them and as long at a time as the slowest to repair: with a store behind the bus, a feeder that fails less
    often but for longer can be the worse one."""
    from services.adequacy.occurrence import resolve_outage_params
    from services.adequacy.redundancy import _detach_solver_model

    if not doubt:
        return n
    _detach_solver_model(n)  # a network with its solver attached cannot be copied
    out = n.copy()
    params = resolve_outage_params(n, "links")
    for group in doubt:
        out_h = params.loc[list(group), "rate"].astype(float)
        repair = params.loc[list(group), "mttr_hours"].astype(float)
        worst = max(group, key=lambda f: (np.nan_to_num(out_h[f], nan=1.0), repair[f]))
        if out_h[worst] > 0.0:  # not without failure data, which the run names itself
            for col, value in (
                ("outage_rate_value", float(out_h[worst])),
                ("outage_rate_basis", params.at[worst, "basis"]),
                ("mttr_hours", float(repair[out_h > 0.0].max(skipna=False))),
            ):
                if col not in out.links.columns:
                    out.links[col] = None if col == "outage_rate_basis" else np.nan
                out.links.at[worst, col] = value
        for size in ("p_nom", "p_nom_opt"):
            out.links.at[worst, size] = float(n.links.loc[list(group), size].sum())
        for other in group:
            if other != worst:
                out.remove("Link", other)
    return out


def partners(n, link: str) -> list[str]:
    """The other feeders of the must-stay-on loads ``link`` feeds; empty where it is no feeder or the only one."""
    from services.adequacy.link_supply import loop_scope

    if link not in n.links.index:
        return []
    try:
        rows = loop_scope(n, keep_zero_capacity=True).critical_feeders
    except Exception:  # noqa: BLE001 - the study itself reports a network it cannot read
        return []
    return sorted({f for g in groups(rows) if link in g for f in g} - {link})


def answer_together(n, link: str) -> None:
    """The answer just given at ``link`` is the answer of all the feeders of its loads."""
    from services.asset_schema import provenance

    said = shared(n, link)
    for other in partners(n, link):
        if shared(n, other) != said:
            n.links.at[other, SHARED_COL] = said
            provenance.mark_customised(n, "Link", other, [SHARED_COL])


def reason(doubt: dict, apart_h: float, together_h: float | None) -> str:
    """Why the goal is not decided and what settles it. Hours a year."""
    from services.adequacy.range_text import _hours
    from services.adequacy.rare_outages import quoted

    stated = [g for g, said in doubt.items() if said == "yes"]
    if stated:
        cut = "both" if {len(g) for g in stated} == {2} else "all of them"
        return (
            f"{'; '.join(map(quoted, stated))} share a trench or a board, so one fault can cut {cut}, and the app can't count that "
            "yet. Plan separate routes and boards, or more supply at the loads."
        )
    without = f"Without electricity {_hours(apart_h)} h a year if they never do, "
    if together_h is None:
        always = "and the year in which they always do could not be calculated."
    else:
        always = f"{_hours(together_h)} h if they always do."
    return (
        f"the goal is reached only if {'; '.join(quoted(g) for g in doubt)} don't fail together, and that is not stated. "
        f"{without}{always} Say whether they share a trench or a board."
    )


def held(doubt: dict, apart_h: float, together_h: float | None) -> dict:
    """Why a goal that is reached only by independent feeders is not decided, in the shape of ``range_certificate``'s
    missing data. Hours a year; ``together_h`` is None where the second run was stopped or failed."""
    return {
        "names": [f for group in doubt for f in group],
        "text": f"Not decided: {reason(doubt, apart_h, together_h)}",
        "holds": True,
        "cause": KEY,
        "apart_h_per_year": apart_h,
        "together_h_per_year": together_h,
    }
