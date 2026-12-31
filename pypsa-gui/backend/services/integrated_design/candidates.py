# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The units on offer (P0), read from the network and the shipped libraries, never from a template name.

* a generator or battery the project itself may build (extendable), in whole units;
* a second transformer beside one that alone feeds a must-stay-on bus, when one of the two can carry its load in every
  hour.
  Only one equal to the first is offered. Two unequal ones share the power by their impedances, not by their sizes,
  and nothing calculates that split yet. Each of the two must carry the whole load, so no split can overload one.

What is not offered is named with its reason (``Offered.left_out``), and the network holds it fixed at the minimum the
project sets. Every cost, size and failure figure carries its source. A unit size is the one of the island settings,
else the project's own module size, else that of the largest existing machine of its kind, else about a tenth of the
electrical peak load; the last two are assumed.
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


#: The columns with which a row says what it costs.
PRICE_FIELDS = (
    "overnight_cost",
    "fom_cost",
    "lifetime",
    "discount_rate",
    "capital_cost",
)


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
    from services.adequacy.unit_sizes import UnitSizeError, named_sizes, unit_sizes
    from services.solver.periodized_costs import (
        fom_horizon_factor,
        periodized_capital_costs,
    )

    big = n.copy()
    demand = _demand(n, cfg)
    peak = float(demand.sum(axis=1).max()) if len(demand.columns) else 0.0
    costs = periodized_capital_costs(n, cfg)
    years = fom_horizon_factor(n)
    found, members, left, refused = [], {}, [], []
    for df, component, kind in (
        ("generators", "Generator", "generator"),
        ("storage_units", "StorageUnit", "storage"),
    ):
        frame = getattr(n, df)
        for name in frame.index[frame.p_nom_extendable.astype(bool)]:
            row = frame.loc[name]
            why = _not_offered(n, df, name, kind, row)
            stage = None
            if why is None:
                stage, why = _stage(n, row.build_year)
            if why is not None:
                left.append(_left(name, why))
                continue
            # What the project builds in any case stays in the network as it is; on offer is what may come on top.
            least = max(0.0, float(row.p_nom_min))
            limit = float(row.p_nom_max) - least
            if not limit > 1e-6 * least:
                left.append(
                    _left(name, f"the project fixes it at its limit of {least:g} MW")
                )
                continue
            # Two entered sizes that differ are refused, whatever the capacity.
            try:
                unit_sizes(n, component, [name], {name: 0.0}, cfg, island)
                named = named_sizes(n, component, name, cfg, island)
            except UnitSizeError as exc:
                refused.append(("Unit size", str(exc)))
                continue
            size, source = _unit_size(n, df, row, named, peak, limit)
            if size is None:
                left.append(_left(name, source))
                continue
            count, source = _count(limit, size, source)
            if count < 1:
                left.append(
                    _left(
                        name,
                        f"its limit of {limit:g} MW is under one unit of {size:g} MW",
                    )
                )
                continue
            if least:
                source = C.Source(
                    source.kind, f"{source.text}; on top of the {least:g} MW it fixes"
                )
            fact = costs.get(df, {}).get(name, {})
            capex = upfront_per_mw(row, _finite(fact.get("overnight_cost")))
            # A price of 0 is one nobody has set. The unit is offered without one, and its sets say so.
            priced = bool(capex)
            q, mttr, outage_source, repair_source = _outage(n, df, name)
            yearly = float(fact["fixed_cost"]) / years if priced else 0.0
            bad = _unusable(name, mttr, capex if priced else 0.0, yearly)
            if bad:
                refused += bad
                continue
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
                    annual_cost_eur=yearly * size if priced else None,
                    unavailability=q,
                    repair_h=mttr,
                    stage=stage,
                    sources={
                        "unit_size": source,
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
                            {"unavailability": outage_source, "repair_h": repair_source}
                            if q is not None
                            else {}
                        ),
                    },
                )
            )
            names = tuple(f"{name} (unit {k + 1})" for k in range(count))
            _add(big, component, df, name, names, size)
            members[str(name)] = names
    if refused:
        # All of them at once, so that nobody corrects one to hear of the next.
        raise Unusable(tuple(dict.fromkeys(refused)))
    _second_transformers(
        n, cfg, big, demand, library, transformer, found, members, left
    )
    _settle(n, big, {c.id for c in found}, {x.id for x in left}, left)
    return Offered(tuple(found), big, members, tuple(left))


class Unusable(ValueError):
    """Values of units on offer that cannot be used. ``reasons``: what each is about, and why."""

    def __init__(self, reasons: tuple[tuple[str, str], ...]):
        self.reasons = reasons
        super().__init__(" ".join(why for _, why in reasons))


def _unusable(name, repair_h, capex, yearly) -> list[tuple[str, str]]:
    out = []
    if repair_h is not None and not 0 <= repair_h < math.inf:
        out.append(("Failure data", f"The repair time of “{name}” is {repair_h:g} h. It must be at least 0. Correct it or clear it."))  # fmt: skip
    if not (0 <= capex < math.inf and 0 <= yearly < math.inf):
        out.append(("Investment cost", f"The investment cost or the yearly cost of “{name}” is negative or not a number. Enter at least 0."))  # fmt: skip
    return out


def _demand(n, cfg):
    """The electrical loads per hour, as the reliability engine reads them (with the case's growth and scaling).
    Hydrogen, ammonia and ore are loads too, in other units. One that is switched off does not count."""
    from services.adequacy.demand import demand_frame_for
    from services.adequacy.metrics import electrical_columns

    out = n.get_switchable_as_dense("Load", "p_set").astype(float)
    basis = demand_frame_for(n, cfg, demand_scaled_in_place=False)
    if basis is not None:
        both = [x for x in out.columns if x in basis.columns]
        out[both] = basis[both]
    on = [x for x in out.columns if bool(n.loads.at[x, "active"])]
    return out[electrical_columns(n, on)].fillna(0.0)


def _unit_size(n, df: str, row, named: list, peak: float, limit: float):
    """``(size, source)`` of one unit, or ``(None, reason)``. ``named``: the sizes the project names
    (``unit_sizes.named_sizes``), of which an entered one goes first. An assumed size never goes beyond the project's limit."""
    if named:
        place, size, assumed = min(named, key=lambda x: x[2])
        return size, C.Source(C.ASSUMED if assumed else "user", f"unit size from {place}")  # fmt: skip
    if df == "generators" and row.name not in n.generators_t.p_max_pu.columns:
        # A row of a wind or solar park or a battery is a whole plant, one of an engine or a turbine is a machine.
        g = n.generators
        built = g.active.astype(bool) & ~g.p_nom_extendable.astype(bool)
        same = g[built & (g.carrier == row.carrier)].p_nom
        if len(same) and 0 < same.max() <= limit:
            return float(same.max()), C.Source(
                C.ASSUMED, f"the size of {same.idxmax()}, which the project has already"
            )
    if not peak > 0:
        return None, "there is no electrical load to size its unit by"
    size = round_size(peak / 10)
    text = f"about a tenth of the electrical peak load of {peak:.0f} MW"
    if 0 < limit < size:
        return limit, C.Source(C.ASSUMED, f"the project's limit, as {text} is more")
    return size, C.Source(C.ASSUMED, text)


def _count(limit, size: float, source: C.Source) -> tuple[int, C.Source]:
    """How many units the project's limit allows. What the source says besides: no limit, or a rest nobody can use."""
    top = _finite(limit)
    if top is None:
        note = f"; at most {UNLIMITED} units, as the project sets no limit"
        return UNLIMITED, C.Source(source.kind, source.text + note)
    count = int(top / size + 1e-9)
    rest = top - count * size
    if count and rest > 1e-6 * top:
        note = f"; {rest:g} MW of the limit of {top:g} MW is no whole unit"
        return count, C.Source(source.kind, source.text + note)
    return count, source


def _stage(n, build_year) -> tuple[str | None, str | None]:
    """``(period, reason not to offer)``: the site's first period a unit of this build year can run in."""
    periods = [int(p) for p in n.investment_periods]
    if not periods:
        return None, None
    later = [p for p in periods if p >= float(build_year)]
    if not later:
        return None, f"its build year {build_year:g} is after the site's last period"
    return str(min(later)), None


def _settle(n, big, offered: set, named: set, left: list) -> None:
    """Leave nothing in ``big`` for a later run to size: what is offered is there unit by unit, and everything else
    the project may build is fixed at the project's minimum and named."""
    for df, component, nom in (
        ("generators", "Generator", "p_nom"),
        ("storage_units", "StorageUnit", "p_nom"),
        ("links", "Link", "p_nom"),
        ("stores", "Store", "e_nom"),
        ("lines", "Line", "s_nom"),
        ("transformers", "Transformer", "s_nom"),
    ):
        frame, now = getattr(n, df), getattr(big, df)
        for name in frame.index[frame[f"{nom}_extendable"].astype(bool)]:
            least = float(frame.at[name, f"{nom}_min"])
            if least <= 0:  # a fixed size of 0 would be refused before each solve
                big.remove(component, name)
            else:
                now.at[name, nom] = least
            if name not in offered and f"not_offered:{name}" not in named:
                left.append(
                    _left(
                        name,
                        f"only generators, batteries and a second transformer are; it counts with its minimum of "
                        f"{least:g} {'MWh' if nom == 'e_nom' else 'MW'}",
                    )
                )
        now = getattr(big, df)
        now[f"{nom}_extendable"] = False
        now[f"{nom}_opt"] = now[nom]


def _left(name: str, why: str, text: str = "") -> C.LeftOut:
    """``text``: what a reader calls it, where that is not its name in the project."""
    return C.LeftOut(
        f"not_offered:{name}",
        f"{text or f'“{name}”'} is not offered: {why}.",
        # The figures stay as they are; the cheapest upgrade could be cheaper with it.
        C.BETTER,
    )


def _no_second(beside: str, why: str) -> C.LeftOut:
    text = f"A second transformer beside “{beside}”"
    return _left(f"a second transformer beside {beside}", why, text)


def _not_offered(n, df: str, name: str, kind: str, row) -> str | None:
    """Why the project's own unit is no candidate. One without outage data is: its sets are held back
    (``C.Candidate``)."""
    from services.solver import bess_roles

    if kind == "storage":
        role = bess_roles.role_of(n.storage_units, name)
        if not bess_roles.hourly_credit(role):
            return "it only smooths the load within the hour"
    if not bool(row.active):
        return "it is switched off"
    # Amounts for the whole plant, not per MW: copied to every unit, each would have all of it.
    series = getattr(n, f"{df}_t")
    for col, what, unset in (
        ("e_sum_max", "energy limit", math.inf),
        ("e_sum_min", "minimum energy", -math.inf),
        ("p_set", "fixed output", None),
        ("inflow", "inflow", 0.0),
        ("state_of_charge_initial", "starting charge", 0.0),
        ("state_of_charge_set", "fixed charge", None),
    ):
        if col not in row.index:
            continue
        value = float(row[col])
        changed = not math.isnan(value) and value != unset
        if changed or (col in series and name in series[col].columns):
            return f"its {what} is one figure for the whole plant, and which unit has how much is not set"
    return None


def _outage(
    n, df: str, name: str
) -> tuple[float | None, float | None, C.Source, C.Source]:
    """The share out and the repair time, each with where it comes from."""
    from services.adequacy.assumed_ranges import SOURCE
    from services.adequacy.occurrence import rate_is_usable, resolve_outage_params

    occ = resolve_outage_params(n, df).loc[name]
    if occ["source"] == "missing" or not rate_is_usable(occ["rate"]):
        return None, None, *[C.Source(C.ASSUMED, "no outage data")] * 2
    mttr = _finite(occ["mttr_hours"])
    if mttr is None:
        return None, None, *[C.Source(C.ASSUMED, "no repair time")] * 2
    known = {
        "carrier_default": C.Source("library", "default of its technology"),
        SOURCE: C.Source(C.ASSUMED, "bad case of the assumed failure data"),
    }
    own = C.Source("user", "outage data of the project")
    rate, repair = (known.get(occ[x], own) for x in ("source", "mttr_source"))
    return float(occ["rate"]), mttr, rate, repair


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
    _copy_profiles(big, df, source, names)


def _copy_profiles(big, df: str, source: str, names) -> None:
    for frame in getattr(big, f"{df}_t").values():
        if source in frame.columns:
            for x in names:
                frame[x] = frame[source]


def _second_transformers(
    n, cfg, big, demand, library, transformer, found, members, left
) -> None:
    from services.adequacy.bop import BOP_LIBRARY, unavailability
    from services.adequacy.link_supply import loop_scope
    from services.integrated_design.reliability import named
    from services.solver.periodized_costs import rates_in_force

    try:
        from gridspine.templates.campus_assets import (
            annualised_cost,
            load_asset_library,
            value,
        )
    except ImportError:  # a build without gridspine
        if loop_scope(n).critical_feeders:
            left.append(
                _left(
                    "a second transformer",
                    "this build of the app has no asset library to size it from",
                    "A second transformer",
                )
            )
        return
    library = library or load_asset_library()
    # The library's own rate is a stand-in: the units beside the transformer are annualised at the project's.
    real = rates_in_force(cfg).real()
    own = {**library, "discount_rate": {"value": real}}
    rating = n.get_switchable_as_dense("Link", "p_max_pu")
    efficiency = n.get_switchable_as_dense("Link", "efficiency")
    default = transformer or BOP_LIBRARY["step_up_transformer"]
    for name in n.transformers.index:
        left.append(
            _no_second(
                name,
                f"“{name}” is a Transformer component, which the reliability run does not let fail",
            )
        )
    for r in loop_scope(n).critical_feeders:
        name = str(r["name"])
        if len(r["feeders"]) != 1 or name not in n.links.index:
            continue
        link = n.links.loc[name]
        if bool(link.p_nom_extendable):
            left.append(_no_second(name, f"the size of “{name}” is not decided yet"))
            continue
        kv = [float(n.buses.at[link[b], "v_nom"]) for b in ("bus0", "bus1")]
        hv, lv = max(kv), min(kv)
        if hv == lv:
            left.append(
                _no_second(
                    name,
                    f"“{name}” has {hv:g} kV on both sides, so it is no transformer; a second cable is not offered yet",
                )
            )
            continue
        mw = float(link.p_nom)
        inside = set(r["pocket_buses"])
        others = [
            str(x)
            for x in n.links.index
            if x != name
            and bool(n.links.at[x, "active"])
            and {n.links.at[x, "bus0"], n.links.at[x, "bus1"]} & inside
        ]
        if others:
            left.append(
                _no_second(
                    name,
                    f"{named(others)} converts power behind it, so what it has to carry is not known",
                )
            )
            continue
        stage, why = _stage(n, link.build_year)
        if why is not None:
            left.append(_no_second(name, why))
            continue
        need = demand[[x for x in demand.columns if n.loads.at[x, "bus"] in inside]]
        need = need.sum(axis=1)
        able = mw * rating[name] * efficiency[name]
        if (able < need).any():
            at = (able - need).idxmin()
            left.append(
                _no_second(
                    name,
                    f"one of the two carries {able[at]:.0f} MW of the {need[at]:.0f} MW behind it",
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
                _no_second(
                    name,
                    f"the asset library has none for {hv:g}/{lv:g} kV",
                )
            )
            continue
        rows.sort(key=lambda t: value(t["s_mva"]))
        pick = next((t for t in rows if value(t["s_mva"]) >= mw), rows[-1])
        # Above the library's largest: its cost per MVA. Never a cheaper guess.
        scale = max(1.0, mw / value(pick["s_mva"]))
        text = f"campus asset library, {pick['id']}, at power factor 1"
        if scale > 1:
            text += f", scaled by size: it stops at {value(pick['s_mva']):g} MVA"
        cost = C.Source(C.ASSUMED, text)
        yearly = C.Source(
            C.ASSUMED, f"{text}; at the project's rate of {real:.3g} a year"
        )
        q, mttr, rate, repair = _outage(n, "links", name)
        outage = {"unavailability": q, "repair_h": mttr}
        if q is None:
            rate = repair = C.Source(C.ASSUMED, default.source)
            outage = {
                "failures_per_year": default.failure_rate_per_year,
                "repair_h": default.mttr_hours,
            }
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
                annual_cost_eur=annualised_cost(pick, own) * scale,
                stage=stage,
                **outage,
                sources={
                    "unit_size": C.Source(C.ASSUMED, f"taken as equal to {name}"),
                    "capex_eur": cost,
                    "annual_cost_eur": yearly,
                    **dict.fromkeys(outage, rate),
                    "repair_h": repair,
                },
            )
        )
        row = link.to_dict() | {
            "p_nom_extendable": False,
            # Its own price: the one of the first is what the project paid for that, often nothing.
            "overnight_cost": value(pick["capex_eur"]) * scale / mw,
            "fom_cost": value(pick["capex_eur"])
            * scale
            * value(pick["opex_frac"])
            / mw,
            "lifetime": value(pick["lifetime_a"]),
            # As it is entered: what reads the row takes the inflation out itself.
            "discount_rate": rates_in_force(cfg).nominal,
            "capital_cost": 0.0,
        }
        if q is None:
            row |= {
                "outage_rate_value": unavailability(
                    default.failure_rate_per_year, default.mttr_hours
                ),
                "outage_rate_basis": "FOR",
                "mttr_hours": default.mttr_hours,
            }
        if stage is not None:
            row["build_year"] = int(stage)
        big.add("Link", cid, **row)
        _copy_profiles(big, "links", name, (cid,))
        left.append(
            C.LeftOut(
                f"equal_transformers:{name}",
                f"The second transformer is taken as equal to {name}, in size and in impedance. One that differs is "
                "not on offer: how two unequal ones share the power is not calculated yet.",
                C.WORSE,
            )
        )
        members[cid] = (cid,)
