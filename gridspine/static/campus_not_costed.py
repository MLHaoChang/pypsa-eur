# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
The equipment of a campus file that the investment table does not cost, each with the reason.

``campus_invest`` buys what fails a check and renews what the file says exists. Everything else has a row with the
status ``not_costed`` and EMPTY cost fields: the study says nothing about its cost, which is not a cost of 0.

- A cable that needs no purchase: only what has to be bought is charged. "Within its rating" is said only when every
  hour and case of the study gives its loading.
- A busbar for which no switchgear is bought: the file states a rating that is enough, the library has no switchgear at
  its voltage, or the grid operator pays the only bay. A stated rating does not say that the board stands there.
- Compensation the file lists without a price: the file has no field that says whether it exists.
- An earthing transformer and a series capacitor (``NO_LIBRARY_KIND``): the library has no such kind.

Equipment that exists is kept (``campus_invest._existing_rows``), and its costs are empty, too, when the library has no
price to replace it with. So are those of an unresolved need that nothing in the library meets. The count takes every
row with empty costs.

Not here: the project's own units, which the project itself costs, and relays, which belong to the switchgear.
A transformer group always has a need and so a row. A busbar without any feeder has no bay and no row.
"""

import pandas as pd

from gridspine.static.branch_years import in_service
from gridspine.static.campus_bays import feeders
from gridspine.static.campus_compliance import _named
from gridspine.templates.campus_assets import library_entries

NOT_COSTED = "not_costed"
#: The campus file's equipment that the library has no kind for: ``{block: (one, several)}``.
NO_LIBRARY_KIND = {
    "earthing_transformers": ("earthing transformer", "earthing transformers"),
    "series_capacitors": ("series capacitor", "series capacitors"),
}
_EXISTS = "and the campus file does not say whether it exists"


def not_costed_count(investment: pd.DataFrame) -> int:
    """How many rows of the investment table have no cost: the one count, written to ``campus_invest_scope.json``."""
    return int(investment["annualised_eur_per_a"].isna().sum())


def _cable_reason(study, name: str, no_solution: tuple) -> str:
    years = getattr(getattr(study, "campus", None), "branch_years", {}).get(name)
    # only the periods the cable stands in have a loading of it (``static/branch_years``)
    cases = sum(
        len(c)
        for (period, _), c in study.flows.items()
        if years is None or in_service(years, period)
    )
    loading = (
        study.line.loc[study.line["cable"].astype(str) == name, "loading_pct"]
        .astype(float)
        .dropna()
    )
    uncounted = "the price of the cable itself is not counted"
    if years is not None and not cases and study.flows:
        return (
            f"nothing to buy: the cable stands in no period of the study; {uncounted}"
        )
    if loading.max() > 100.0 + 1e-9:  # without a loading: NaN, so False
        return f"loaded to {loading.max():.1f} %, and the study chose no other cable; {uncounted}"
    if no_solution:
        return (
            f"loading not judged: no load-flow solution in {_named(no_solution)}, so whether a purchase is needed is "
            f"not known; {uncounted}"
        )
    if not cases or len(loading) < cases:
        return (
            f"loading not judged: only {len(loading)} of the {cases} load-flow cases give it, so whether a purchase "
            f"is needed is not known; {uncounted}"
        )
    return f"nothing to buy: loaded to at most {loading.max():.1f} % in every hour and case of the study; {uncounted}"


def _bus_reason(rows: pd.DataFrame, library: dict) -> str:
    kv, rated = float(rows["vn_kv"].iloc[0]), rows["rated_ka"].astype(float)
    if rated.isna().any():
        if not library_entries(library, "switchgear", vn_kv=kv):
            return f"no price: the library has no switchgear at {kv:g} kV"
        return "the campus file states no short-circuit rating, and the study chose no switchgear"
    ka = f"the campus file states a rating of {rated.min():g} kA"
    judged = [str(a).lower() for a in rows["adequate"]]
    if "false" in judged:
        return f"{ka}, which is not enough, and the study chose no switchgear; the board is not costed"
    if set(judged) != {"true"} or rows[["ikss_max_ka", "ip_max_ka"]].isna().any(
        axis=None
    ):
        return f"{ka}; whether that is enough is not judged in every period; the board is not costed"
    return f"nothing to buy: {ka}, which is enough in every period; the price of the board itself is not counted"


def not_costed(
    campus: dict, study, library: dict, bays, covered: set, no_solution: tuple
) -> list:
    """
    ``[(need, reason)]`` for the final ``study`` of the file's ``campus``. ``covered``: the needs that have a row
    already. ``bays`` is the study's ``BayRule``; ``no_solution``: the ``(period, hour, case)`` without a load-flow
    solution or without the reactive correction.
    """
    out = []
    for name in campus.get("cables") or {}:
        if f"cable {name}" not in covered:
            out.append((f"cable {name}", _cable_reason(study, str(name), no_solution)))
    for x in campus.get("compensation") or []:
        if f"compensation {x['name']}" not in covered:
            lid = x.get("library_id")
            price = (
                f"its library entry “{lid}” is not in the library the run used"
                if lid
                else "its price is not known"
            )
            out.append((f"compensation {x['name']}", f"{price}, {_EXISTS}"))
    for block, (one, several) in NO_LIBRARY_KIND.items():
        reason = f"no price: the equipment library has no {several}, {_EXISTS}"
        out += [(f"{one} {name}", reason) for name in campus.get(block) or {}]
    for bus, rows in study.short_circuit.groupby("bus", sort=False):
        bus = str(bus)
        if f"switchgear {bus}" in covered or not feeders(
            campus, bus, bays.built, absent=bays.absent
        ):
            continue
        paid = "the grid operator pays the bay of the grid connection"
        mine = feeders(campus, bus, bays.built, bays.grid_side, bays.absent)
        reason = _bus_reason(rows, library) if mine else paid
        if mine and not bays.grid_side and str(campus["pcc"]["bus"]) == bus:
            reason = f"{paid}; for the site's own bays: {reason}"
        out.append((f"switchgear {bus}", reason))
    return out
