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

A transformer group always has a need and so a row, and compensation is kept (``campus_invest._existing_rows``). A
busbar without any feeder has no bay and no row.
"""

import pandas as pd

from gridspine.static.campus_bays import feeders
from gridspine.templates.campus_assets import library_entries

NOT_COSTED = "not_costed"


def not_costed_count(investment: pd.DataFrame) -> int:
    """How many items of the investment table are not costed: the one count, written to ``campus_invest_scope.json``."""
    return int((investment["status"] == NOT_COSTED).sum())


def _cable_reason(study, name: str) -> str:
    cases = sum(len(c) for c in study.flows.values())
    loading = (
        study.line.loc[study.line["cable"].astype(str) == name, "loading_pct"]
        .astype(float)
        .dropna()
    )
    not_costed = "the price of the cable itself is not counted"
    if len(loading) and loading.max() > 100.0 + 1e-9:
        return f"loaded to {loading.max():.1f} %, and the study chose no other cable; {not_costed}"
    if not cases or len(loading) < cases:
        return (
            f"loading not judged: only {len(loading)} of the {cases} load-flow cases give it, so whether a purchase "
            f"is needed is not known; {not_costed}"
        )
    return f"nothing to buy: loaded to at most {loading.max():.1f} % in every hour and case of the study; {not_costed}"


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
    if set(judged) != {"true"}:
        return f"{ka}; whether that is enough is not judged in every period; the board is not costed"
    return f"nothing to buy: {ka}, which is enough in every period; the price of the board itself is not counted"


def not_costed(campus: dict, study, library: dict, bays, covered: set) -> list:
    """
    ``[(need, reason)]`` for the final ``study`` of the file's ``campus``. ``covered``: the needs that have a row
    already. ``bays`` is the study's ``BayRule``.
    """
    out = []
    for name, cable in (campus.get("cables") or {}).items():
        if f"cable {name}" not in covered and not cable.get("existing"):
            out.append((f"cable {name}", _cable_reason(study, str(name))))
    for bus, rows in study.short_circuit.groupby("bus", sort=False):
        bus = str(bus)
        if f"switchgear {bus}" in covered or not feeders(campus, bus, bays.built):
            continue
        paid = "the grid operator pays the bay of the grid connection"
        mine = feeders(campus, bus, bays.built, bays.grid_side)
        reason = _bus_reason(rows, library) if mine else paid
        if mine and not bays.grid_side and str(campus["pcc"]["bus"]) == bus:
            reason += f"; {paid}"
        out.append((f"switchgear {bus}", reason))
    return out
