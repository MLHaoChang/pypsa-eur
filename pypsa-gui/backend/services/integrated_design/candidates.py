# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The units on offer (P0), read from the network and the shipped libraries, never from a template name.

* a generator or battery the project itself may build (extendable), in whole units;
* a second transformer beside one that alone feeds a must-stay-on bus, when one of the two can carry its load.
  Only one equal to the first is offered. Two unequal ones share the power by their impedances, not by their sizes,
  and nothing calculates that split yet. Each of the two must carry the whole load, so no split can overload one.

What is not offered is named with its reason (``Offered.left_out``). Every cost, size and failure figure carries its
source; a unit size nobody has set is about a tenth of the peak load, marked assumed.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass

from services.integrated_design import contracts as C

#: Largest number of units of one kind on offer when the project sets no upper limit.
UNLIMITED = 10
#: How far a bus voltage may be from a library row's, as a share.
SAME_KV = 0.05


@dataclass(frozen=True)
class Offered:
    """The offer, the network with every offered unit in it, and the component names per candidate."""

    candidates: tuple[C.Candidate, ...]
    network: object
    members: Mapping[str, tuple[str, ...]]
    left_out: tuple[C.LeftOut, ...]


def _finite(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def round_size(mw: float) -> float:
    """The nearest of 1, 2 or 5 times a power of ten, for a unit size nobody has set."""
    power = 10.0 ** math.floor(math.log10(mw))
    steps = [k * power for k in (1.0, 2.0, 5.0, 10.0)]
    return min(steps, key=lambda s: abs(math.log(mw / s)))


def upfront_per_mw(row: Mapping, resolved: float | None) -> float | None:
    """EUR per MW paid up front. A battery priced in a power and an energy part is their sum: PyPSA's own figure
    would work back from the yearly cost with one lifetime for both parts, which gives another number."""
    power = _finite(row.get("inv_power_overnight"))
    energy = _finite(row.get("inv_energy_overnight"))
    if power is not None and energy is not None:
        return power + energy * float(row.get("max_hours") or 0.0)
    return resolved


def offer(
    n,
    cfg,
    island: Mapping | None = None,
    library: Mapping | None = None,
    transformer=None,
) -> Offered:
    """The offer for network ``n`` (left untouched). ``island``: the project's island settings, for a genset's unit
    size; ``library``: the campus asset library; ``transformer``: the outage data of a site transformer, a
    ``BopDefault`` (the shipped one when None)."""
    from services.solver.periodized_costs import periodized_capital_costs

    big = n.copy()
    units_of = (island or {}).get("units") or {}
    peak = float(n.get_switchable_as_dense("Load", "p_set").sum(axis=1).max())
    costs = periodized_capital_costs(n, cfg)
    years = _years(n)
    found, members, left = [], {}, []
    for df, component, kind in (
        ("generators", "Generator", "generator"),
        ("storage_units", "StorageUnit", "storage"),
    ):
        frame = getattr(n, df)
        for name in frame.index[frame.p_nom_extendable.astype(bool)]:
            row = frame.loc[name]
            why = _not_offered(n, name, kind)
            fact = costs.get(df, {}).get(name, {})
            capex = upfront_per_mw(row, _finite(fact.get("overnight_cost")))
            # A price of 0 is one nobody has set. The unit is offered without one, and its sets say so.
            priced = bool(capex)
            if why is not None:
                left.append(_left(name, why))
                continue
            size = _finite(
                ((units_of.get(name) or {}).get("unit_mw") or {}).get("value")
            )
            size_source = "unit size in the project's island settings"
            if not size:
                if not peak > 0:
                    left.append(_left(name, "there is no load to size its unit by"))
                    continue
                size = round_size(peak / 10)
                size_source = f"about a tenth of the peak load of {peak:.0f} MW"
            top = _finite(row.p_nom_max)
            count = UNLIMITED if top is None else int(top / size + 1e-9)
            if top is None:
                size_source += (
                    f"; at most {UNLIMITED} units, as the project sets no limit"
                )
            if count < 1:
                left.append(_left(name, f"its limit is under one unit of {size:g} MW"))
                continue
            q, mttr, outage_source = _outage(n, df, name)
            found.append(
                C.Candidate(
                    id=str(name),
                    label=str(name),
                    component=component,
                    kind=kind,
                    unit_size=size,
                    unit="MW",
                    max_units=count,
                    capex_eur=capex * size if priced else None,
                    annual_cost_eur=float(fact["fixed_cost"]) / years * size
                    if priced
                    else None,
                    unavailability=q,
                    repair_h=mttr,
                    sources={
                        "unit_size": C.Source(C.ASSUMED, size_source),
                        **(
                            {
                                "capex_eur": C.Source(
                                    "user", "the project's own cost inputs"
                                ),
                                "annual_cost_eur": C.Source(
                                    C.CALCULATED, "yearly cost the optimisation uses"
                                ),
                            }
                            if priced
                            else {}
                        ),
                        **(
                            {"unavailability": outage_source, "repair_h": outage_source}
                            if q is not None
                            else {}
                        ),
                    },
                )
            )
            names = tuple(f"{name} (unit {k + 1})" for k in range(count))
            _add(big, component, df, name, names, size)
            members[str(name)] = names
    _second_transformers(n, big, library, transformer, found, members, left)
    for df in ("generators", "storage_units", "links"):
        frame = getattr(big, df)
        if df != "links":
            big.remove(
                "Generator" if df == "generators" else "StorageUnit",
                [x for x in getattr(n, df).index[getattr(n, df).p_nom_extendable]],
            )
            frame = getattr(big, df)
        frame["p_nom_extendable"] = False
        frame["p_nom_opt"] = frame["p_nom"]
    return Offered(tuple(found), big, members, tuple(left))


def _left(name: str, why: str) -> C.LeftOut:
    return C.LeftOut(
        f"not_offered:{name}",
        f"{name} is not offered: {why}.",
        # The figures stay as they are; the cheapest upgrade could be cheaper with it.
        C.BETTER,
    )


def _not_offered(n, name: str, kind: str) -> str | None:
    """Why the project's own unit is no candidate. One without outage data is: its sets are held back
    (``C.Candidate``)."""
    from services.solver import bess_roles

    if kind == "storage":
        role = bess_roles.role_of(n.storage_units, name)
        if not bess_roles.hourly_credit(role):
            return "it only smooths the load within the hour"
    return None


def _outage(n, df: str, name: str) -> tuple[float | None, float | None, C.Source]:
    from services.adequacy.occurrence import rate_is_usable, resolve_outage_params

    occ = resolve_outage_params(n, df).loc[name]
    if occ["source"] == "missing" or not rate_is_usable(occ["rate"]):
        return None, None, C.Source(C.ASSUMED, "no outage data")
    own = occ["source"] != "carrier_default"
    return (
        float(occ["rate"]),
        _finite(occ["mttr_hours"]),
        C.Source("user", "outage data of the project")
        if own
        else C.Source("library", "default of its technology"),
    )


def _years(n) -> float:
    from services.adequacy.metrics import horizon_years

    return float(horizon_years(n)) or 1.0


def _add(big, component: str, df: str, source: str, names, size: float) -> None:
    """Copies of ``source`` as fixed units of ``size``, profiles included."""
    row = getattr(big, df).loc[source].to_dict()
    row |= {
        "p_nom": size,
        "p_nom_min": 0.0,
        "p_nom_max": size,
        "p_nom_extendable": False,
    }
    big.add(component, list(names), **row)
    dynamic = getattr(big, f"{df}_t")
    for frame in dynamic.values():
        if source in frame.columns:
            for x in names:
                frame[x] = frame[source]


def _second_transformers(n, big, library, transformer, found, members, left) -> None:
    from services.adequacy.bop import BOP_LIBRARY, unavailability
    from services.adequacy.link_supply import loop_scope
    from gridspine.templates.campus_assets import (
        annualised_cost,
        load_asset_library,
        value,
    )

    library = library or load_asset_library()
    load = n.get_switchable_as_dense("Load", "p_set")
    default = transformer or BOP_LIBRARY["step_up_transformer"]
    for r in loop_scope(n).critical_feeders:
        name = str(r["name"])
        if len(r["feeders"]) != 1 or name not in n.links.index:
            continue
        link = n.links.loc[name]
        kv = [float(n.buses.at[link[b], "v_nom"]) for b in ("bus0", "bus1")]
        hv, lv = max(kv), min(kv)
        if hv == lv:
            continue
        mw = float(link.p_nom)
        behind = n.loads.index[n.loads.bus.isin(r["pocket_buses"])]
        need = float(load[behind].sum(axis=1).max())
        able = mw * float(link.efficiency)
        if able < need:
            left.append(
                _left(
                    f"a second transformer beside {name}",
                    f"one of the two carries {able:.0f} MW of the {need:.0f} MW behind it",
                )
            )
            continue
        rows = [
            t
            for t in library["transformers"]
            if abs(value(t["hv_kv"]) - hv) <= SAME_KV * hv
            and abs(value(t["lv_kv"]) - lv) <= SAME_KV * lv
        ]
        if not rows:
            left.append(
                _left(
                    f"a second transformer beside {name}",
                    f"the asset library has none for {hv:g}/{lv:g} kV",
                )
            )
            continue
        rows.sort(key=lambda t: value(t["s_mva"]))
        pick = next((t for t in rows if value(t["s_mva"]) >= mw), rows[-1])
        # Above the library's largest: its cost per MVA. Never a cheaper guess.
        scale = max(1.0, mw / value(pick["s_mva"]))
        text = f"campus asset library, {pick['id']}"
        if scale > 1:
            text += f", scaled by size: it stops at {value(pick['s_mva']):g} MVA"
        cost = C.Source(C.ASSUMED, text)
        rate = C.Source(C.ASSUMED, default.source)
        cid = f"{name} (2)"
        found.append(
            C.Candidate(
                id=cid,
                label=f"Second transformer beside {name}",
                component="Link",
                kind="transformer",
                unit_size=mw,
                unit="MW",
                max_units=1,
                capex_eur=value(pick["capex_eur"]) * scale,
                annual_cost_eur=annualised_cost(pick, library) * scale,
                failures_per_year=default.failure_rate_per_year,
                repair_h=default.mttr_hours,
                sources={
                    "unit_size": C.Source(C.ASSUMED, f"taken as equal to {name}"),
                    "capex_eur": cost,
                    "annual_cost_eur": cost,
                    "failures_per_year": rate,
                    "repair_h": rate,
                },
            )
        )
        row = link.to_dict() | {
            "outage_rate_value": unavailability(
                default.failure_rate_per_year, default.mttr_hours
            ),
            "mttr_hours": default.mttr_hours,
            "p_nom_extendable": False,
        }
        big.add("Link", cid, **row)
        left.append(
            C.LeftOut(
                f"equal_transformers:{name}",
                f"The second transformer is taken as equal to {name}, in size and in impedance. One that differs is "
                "not on offer: how two unequal ones share the power is not calculated yet.",
                C.WORSE,
            )
        )
        members[cid] = (cid,)
