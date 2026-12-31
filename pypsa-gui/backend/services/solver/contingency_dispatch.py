"""Normal and emergency co-optimisation on shared capacities (DC study chain 26).

A two-stage problem in one LP. The first stage is the network's own model: the capacities (``p_nom``) and the
normal dispatch over the time base, exactly as PyPSA builds it. The second stage adds, for each contingency
scenario s, a corrective dispatch of the critical load on the SAME capacity variables:

    π_s = f_s · D_s / 8760     the share of the year spent in s (an event of frequency f_s per year and
                               duration D_s hours starts at any time with equal likelihood); the expected-value
                               (risk-neutral) reading. A max-over-t criterion is N-1 security, which scuc covers.

    p_s[g,t] ≤ p_max_pu[g,t] · P_g           each Generator that survives s (P_g its p_nom variable, or the
                                             constant when not extendable); an outaged one has no variable
    d_s[u,t] ≤ p_max_pu[u,t] · P_u           each surviving StorageUnit's discharge
    d_s[u,t] · D_s / η_u ≤ soc[u,t]          ... sustained for D_s out of the normal stage's state of charge,
                                             η_u = efficiency_dispatch; soc[u,t] is PyPSA's end-of-snapshot SOC.
                                             An empty battery covers nothing and no energy is counted twice
    i_s[l,t] ≤ p_max_pu[l,t] · η_l · P_l     each surviving grid-import Link (``adequacy._grid_imports``),
                                             delivered power
    Σ p_s + Σ d_s + Σ i_s + shed_s[t] = L_c(t)    the critical load, on a copper plate
    shed_s[t] ≥ 0

    objective += Σ_s π_s · Σ_t w_t · (Σ_g mc_g·p_s + Σ_u mc_u·d_s + Σ_l c_l(t)·i_s + voll·shed_s)

w_t is ``snapshot_weightings.objective``, the weighting PyPSA's own objective uses. c_l(t) = (mc_l + the
cheapest marginal cost on the link's bus0)/η_l: a Generator on the bus0 of an import link is the grid behind
it, reaches the site only through that link, and does not take part in stage 2 on its own.

The normal stage stays costed for the full year, not for (1 − Σ π_s): event hours are costed on top of normal
operation. This keeps a run without scenarios identical to the network's own LP.

What is outaged is decided by one rule: the scenario's ``outaged`` set. ``kind`` is a label only (a grid_loss
scenario that does not name an import keeps it); the builders below fill the set from the network.

Expected shortfall ES_s = π_s · Σ_t w_t · shed_s[t] (MWh/yr). The shed variable keeps every scenario feasible:
a contingency with no feasible corrective dispatch shows up as ES_s > 0, never as an infeasible LP. Coverage is
economic: the optimiser builds for a scenario only while π_s·Σw·voll exceeds the avoided capacity and running
cost, so a low voll leaves a scenario short on purpose. The per-mode cost split is emergency_s = π_s·Σ_t w_t·(...)
read from the solved primal values, and normal = objective − Σ_s emergency_s.

A supply takes part in a scenario only in the hours in which an open path leads from it to a critical load with
demand, over the branches that survive the scenario and without the import Links (E4-38, ``reaching``); an import
also needs a supply behind it. Elsewhere its p_max_pu above reads 0. A scenario may lose a Line or Transformer
too. Critical loads that nothing open joins are refused: the copper plate would let one cover for the other.

Scope (disclosed in ``result``): stage 2 is a copper plate (no network flows), has no ramping or unit
commitment (the corrective dispatch is the post-event steady state), and dispatches Generators, StorageUnits
and grid-import Links only, active and on an electrical bus; Stores and other Links are not modelled and not
credited. Single-period networks only; a multi-period network is refused. Energy figures are over the time base
Σ_t w_t (``time_base_h`` in ``result``); they are per year only when that base is 8760 h.

Size: stage 2 adds scenarios × (generators + storage units + imports + 1) × snapshots variables, the +1 being
the shed, refused above ``MAX_STAGE2_VARIABLES`` before any build. The solve chain wraps it from
``SolverConfig.contingency_scenarios`` (``_wrap_with_contingency_dispatch``); with no scenarios the LP is the
network's own.
"""

from __future__ import annotations

import math
import numbers
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from services.adequacy.slack import slack_generator_mask
from services.carrier_kind import electric_buses, electric_loads
from services.period_utils import stage_count
from services.solver.adequacy import _grid_imports
from services.solver.operating_reserve import _dense
from services.solver.runtime import _safe_log

HOURS_PER_YEAR = 8760.0
# Keys of result()'s cost split; a scenario of that name would overwrite one.
RESERVED_NAMES = frozenset({"normal", "emergency"})
KINDS = ("grid_loss", "unit_trip", "fuel_interruption", "common_cause")
PREFIX = "Contingency"
LABEL = "Contingency co-optimisation"


class ContingencyDispatchError(ValueError):
    """Inputs that cannot be co-optimised; the message names the scenario and field."""


@dataclass(frozen=True)
class Scenario:
    """One contingency: what is lost, how often (events per year) and for how long (hours per event)."""

    name: str
    kind: str
    outaged: tuple[tuple[str, str], ...]
    frequency_per_year: float
    duration_h: float

    @property
    def weight(self) -> float:
        """π_s, the share of the year spent in this scenario."""
        return self.frequency_per_year * self.duration_h / HOURS_PER_YEAR

    def lost(self, component: str) -> set[str]:
        return {x for c, x in self.outaged if c == component}


def _is_pair(e) -> bool:
    """A (component, name) pair of text: the only outaged entry that can name a network element."""
    return (
        isinstance(e, (tuple, list))
        and len(e) == 2
        and all(isinstance(y, str) for y in e)
    )


def _removed(n) -> frozenset[str]:
    """The names the fork's mix removed from ``n`` (``mix.removed_names``): not built, so a reference to one is
    exempt, never refused (GK A R2). Empty on any other network."""
    from services.study_chain.mix import removed_names

    return removed_names(n)


def _prune(group, gone):
    """``group`` without the members in ``gone``; ``group`` itself when none is."""
    from dataclasses import replace

    if not any(m in gone for m in group.members):
        return group
    return replace(group, members=tuple(m for m in group.members if m not in gone))


def _positive(x) -> bool:
    return (
        isinstance(x, numbers.Real)
        and not isinstance(x, bool)
        and math.isfinite(x)
        and x > 0
    )


def imports(n) -> list[str]:
    """The grid-import Links (``adequacy._grid_imports``), sorted."""
    return sorted(_grid_imports(n, electric_buses(n)) or [])


#: What a scenario may lose besides the participants: a way, not a supply.
WAYS = {"Line": "lines", "Transformer": "transformers"}


def _without(n, s) -> list[tuple[str, str]]:
    """The branches stage 2 of ``s`` has no path over: the import Links (counted as supply) and what ``s`` loses."""
    lost = [(WAYS.get(c, "links"), x) for c, x in s.outaged if c in WAYS or c == "Link"]
    return [("links", x) for x in imports(n)] + lost


def reaching(n, sns, s, critical_loads) -> dict[str, pd.DataFrame]:
    """Per participating component, 1.0 where the element can serve a critical load in ``s``, else 0.0."""
    from services.adequacy.connected import critical_reach
    from services.adequacy.supply_reach import fed_hours

    without = _without(n, s)
    gets_there, _parts = critical_reach(n, critical_loads, without)
    never = np.zeros(len(n.snapshots), dtype=bool)
    at = n.snapshots.get_indexer(pd.Index(sns))
    out = {}
    for comp, names in participants(n).items():
        df = n.components[comp].static
        cols = {}
        for x in names:
            bus = str(df.at[x, "bus1" if comp == "Link" else "bus"])
            on = gets_there.get(bus, never)
            if comp == "Link" and on.any():
                grid = str(df.at[x, "bus0"])
                on = on & fed_hours(n, grid, without=without, planning=True)
            cols[x] = on[at].astype(float)
        out[comp] = pd.DataFrame(cols, index=sns, columns=names)
    return out


def cut_off(n, scenarios, critical_loads) -> dict[str, dict[str, int]]:
    """``{scenario: {supply: snapshots without an open path to a critical load that has demand}}``; empty when every
    surviving supply always has one."""
    demand = critical_demand(n, n.snapshots, critical_loads).to_numpy(dtype=float) > 0
    out: dict[str, dict[str, int]] = {}
    for s in scenarios:
        for comp, on in reaching(n, n.snapshots, s, critical_loads).items():
            for x in on.columns:
                hours = int(((on[x].to_numpy() == 0) & demand).sum())
                if hours and x not in s.lost(comp):
                    out.setdefault(s.name, {})[str(x)] = hours
    return out


def issues(n, scenarios, critical_loads, voll) -> list[str]:
    """Why these inputs cannot be co-optimised on ``n``, each naming the scenario and field; empty when they can."""
    out: list[str] = []
    if not scenarios:
        return out
    if stage_count(n):
        out.append(
            "network: multi-period networks are not supported by contingency co-optimisation"
        )
    if not _positive(voll):
        out.append(f"voll: must be a finite number > 0, got {voll}")
    if isinstance(critical_loads, (str, bytes)):
        # GK A N2: a bare name would split into characters.
        out.append(
            f"critical_loads: a list of load names, not one string ('{critical_loads}')"
        )
        loads = []
    else:
        loads = [str(x) for x in critical_loads or []]
        if not loads:
            out.append("critical_loads: no critical load to cover")
    gone = _removed(n)
    missing = sorted(x for x in loads if x not in n.loads.index and x not in gone)
    if missing:
        out.append(f"critical_loads: not in the network: {missing}")
    electric = set(electric_loads(n))
    off = sorted(x for x in loads if x in n.loads.index and str(x) not in electric)
    if off:
        out.append(f"critical_loads: not on an electrical bus: {off}")
    inactive = sorted(
        x for x in loads if x in n.loads.index and not bool(n.loads.at[x, "active"])
    )
    if inactive:
        out.append(f"critical_loads: not active: {inactive}")
    allowed = {k: set(v) for k, v in participants(n).items()}
    ways = {
        c: {str(x) for x in df.index[df["active"].astype(bool)]}
        for c, df in (("Line", n.lines), ("Transformer", n.transformers))
    }
    units = n.storage_units
    for u in allowed["StorageUnit"]:
        eta = units.at[u, "efficiency_dispatch"]
        if not _positive(eta):
            out.append(
                f"StorageUnit '{u}'.efficiency_dispatch: must be a finite number > 0, got {eta}"
            )
    seen: set[str] = set()
    for s in scenarios:
        label = f"scenario '{s.name}'"
        if s.name in RESERVED_NAMES:
            out.append(
                f"{label}.name: '{s.name}' names a cost mode; choose another name"
            )
        if not s.name or s.name in seen:
            out.append(f"{label}.name: must be non-empty and unique")
        seen.add(s.name)
        if s.kind not in KINDS:
            out.append(f"{label}.kind: unknown '{s.kind}' (one of {', '.join(KINDS)})")
        if not s.outaged:
            out.append(f"{label}.outaged: nothing is outaged")
        for entry in s.outaged or ():
            if not _is_pair(entry):
                out.append(f"{label}.outaged: {entry} is not a (component, name) pair")
                continue
            comp, name = entry
            if name in gone and not any(name in v for v in allowed.values()):
                continue  # not built in this mix: nothing to outage
            if comp in ways:
                if name not in ways[comp]:
                    out.append(
                        f"{label}.outaged: '{name}' is not an active {comp} of the network"
                    )
            elif comp not in allowed:
                out.append(
                    f"{label}.outaged: {comp} '{name}' cannot be outaged "
                    "(a Generator, StorageUnit, grid-import Link, Line or Transformer)"
                )
            elif name not in allowed[comp]:
                what = "grid-import Link" if comp == "Link" else f"participating {comp}"
                out.append(f"{label}.outaged: '{name}' is not a {what} of the network")
        f, d = s.frequency_per_year, s.duration_h
        if not _positive(f):
            out.append(
                f"{label}.frequency_per_year: must be a finite number > 0, got {f}"
            )
        if not _positive(d):
            out.append(f"{label}.duration_h: must be a finite number > 0, got {d}")
        if _positive(f) and _positive(d) and f * d >= HOURS_PER_YEAR:
            out.append(
                f"{label}.frequency_per_year × duration_h: must stay below a year ({f * d:g} h)"
            )
    if not out:
        out += _apart(n, scenarios, loads)
    # Σ π over the scenarios that are valid on their own (an invalid one is already named above).
    weights = [
        s.weight
        for s in scenarios
        if _positive(s.frequency_per_year)
        and _positive(s.duration_h)
        and s.weight < 1.0
    ]
    if sum(weights) >= 1.0:
        out.append(
            f"scenarios: their shares of the year must sum below 1 (Σ π = {sum(weights):g})"
        )
    size = stage2_variables(n, n.snapshots, scenarios, base=allowed)
    if size > MAX_STAGE2_VARIABLES:
        out.append(
            f"scenarios: stage 2 would add {size:,} variables, above the cap of "
            f"{MAX_STAGE2_VARIABLES:,} (MAX_STAGE2_VARIABLES); use fewer scenarios or snapshots"
        )
    return out


def _apart(n, scenarios, loads) -> list[str]:
    """A scenario whose critical loads nothing open joins, by name: added up, one part's surplus would cover the
    other's shortfall."""
    from services.adequacy.connected import critical_reach

    out = []
    here = [x for x in loads if x in n.loads.index]
    for s in scenarios:
        _reach, parts = critical_reach(n, here, _without(n, s))
        if parts is not None:
            out.append(
                f"scenario '{s.name}': its critical loads lie apart, no open connection joins {parts.name} in "
                f"{int(parts.hours.sum())} of {len(parts.hours)} time steps. The calculation adds up all supply, so "
                "one part's surplus would cover the other's shortfall; join them, or study each part on its own"
            )
    return out


# G10: the most stage-2 variables a solve may add; above it the inputs are refused before any build.
MAX_STAGE2_VARIABLES = 2_000_000


def stage2_variables(n, snapshots, scenarios, *, base=None) -> int:
    """Σ_s (surviving generators + storage units + imports + 1 shed) × snapshots: the variables stage 2 adds."""
    base = base if base is not None else {k: set(v) for k, v in participants(n).items()}
    per = 0
    for s in scenarios:
        outaged = {tuple(e) for e in (s.outaged or ()) if _is_pair(e)}
        per += 1 + sum(
            1 for comp, names in base.items() for x in names if (comp, x) not in outaged
        )
    return per * len(snapshots)


def check(n, scenarios, critical_loads, voll) -> None:
    """Raise ``ContingencyDispatchError`` naming every problem; nothing when the inputs are valid."""
    bad = issues(n, scenarios, critical_loads, voll)
    if bad:
        raise ContingencyDispatchError("; ".join(bad))


def participants(n) -> dict[str, list[str]]:
    """The elements that may serve the critical load in stage 2 (before a scenario's outages): active, and for
    Generators and StorageUnits on an electrical bus; slack Generators and the grid behind an import excluded."""
    elec = electric_buses(n)

    def on(df, name) -> bool:
        return bool(df.at[name, "active"]) and str(df.at[name, "bus"]) in elec

    links = [x for x in imports(n) if bool(n.links.at[x, "active"])]
    grid_buses = set(n.links.loc[links, "bus0"].astype(str)) if links else set()
    gens = n.generators
    slack = slack_generator_mask(gens) if len(gens) else pd.Series(dtype=bool)
    keep = [
        str(g)
        for g in gens.index
        if on(gens, g)
        and not bool(slack.get(g, False))
        and str(gens.at[g, "bus"]) not in grid_buses
    ]
    units = n.storage_units
    return {
        "Generator": keep,
        "StorageUnit": [str(u) for u in units.index if on(units, u)],
        "Link": links,
    }


def not_modelled(n) -> dict[str, list[str]]:
    """The elements stage 2 does not dispatch: not modelled, not credited."""
    links = set(participants(n)["Link"])
    return {
        "Store": sorted(map(str, n.stores.index)),
        "Link": sorted(str(x) for x in n.links.index if str(x) not in links),
    }


def critical_demand(n, sns, critical_loads) -> pd.Series:
    """L_c(t): the summed ``p_set`` of the critical loads."""
    return _dense(n, "Load", "p_set", sns, list(critical_loads)).sum(axis=1)


def _import_price(n, sns, links) -> pd.DataFrame:
    """c_l(t) = (mc_l + the cheapest marginal cost on bus0) / η_l, per delivered MWh. Only an active,
    non-slack Generator prices the grid behind the link: the filter ``participants`` applies (GK A N1)."""
    mc = _dense(n, "Link", "marginal_cost", sns, links)
    eff = _dense(n, "Link", "efficiency", sns, links)
    gens = n.generators
    slack = slack_generator_mask(gens) if len(gens) else pd.Series(dtype=bool)
    live = [
        str(g)
        for g in gens.index
        if bool(gens.at[g, "active"]) and not bool(slack.get(g, False))
    ]
    gmc = _dense(n, "Generator", "marginal_cost", sns, live)
    out = {}
    for link in links:
        bus0 = str(n.links.at[link, "bus0"])
        behind = [g for g in live if str(gens.at[g, "bus"]) == bus0]
        upstream = gmc[behind].min(axis=1) if behind else pd.Series(0.0, index=sns)
        out[link] = (mc[link] + upstream) / eff[link]
    return pd.DataFrame(out, index=sns, columns=links)


def _capacity(m, comp: str, n, names):
    """P per name: the p_nom variable for the extendable names, the constant for the rest."""
    import xarray as xr

    key = f"{comp}-p_nom"
    var = m.variables[key] if key in m.variables else None
    ext = [x for x in names if var is not None and x in var.indexes["name"]]
    fixed = [x for x in names if x not in set(ext)]
    const = xr.DataArray(
        n.components[comp].static.loc[fixed, "p_nom"].astype(float).to_numpy()
        if fixed
        else np.zeros(0),
        dims=["name"],
        coords={"name": fixed},
    )
    return (var.sel(name=ext) if ext else None), const


def add_rows(n, snapshots, scenarios, *, critical_loads, voll) -> int:
    """Add the stage-2 variables, rows and objective terms; returns the number of rows added."""
    import xarray as xr

    from services.adequacy.energization import scheduled_groups

    if not scenarios:
        return 0
    m = n.model
    sns = pd.Index(snapshots)
    coord = sns.rename("snapshot")
    w = n.snapshot_weightings["objective"].reindex(sns).astype(float)
    w_da = xr.DataArray(w.to_numpy(), dims=["snapshot"], coords={"snapshot": coord})
    demand = xr.DataArray(
        critical_demand(n, sns, critical_loads).to_numpy(dtype=float),
        dims=["snapshot"],
        coords={"snapshot": coord},
    )
    base = participants(n)
    rows = 0
    cost = 0

    def frame(df: pd.DataFrame, names):
        return xr.DataArray(
            df[names].to_numpy(dtype=float),
            dims=["snapshot", "name"],
            coords={"snapshot": coord, "name": names},
        )

    def bounded(tag, comp, names, cap, short):
        """A variable per (snapshot, name) held to cap × P."""
        nonlocal rows
        var_part, const = _capacity(m, comp, n, names)
        x = m.add_variables(
            lower=0.0,
            coords=[coord, pd.Index(names, name="name")],
            name=f"{tag}-{short}",
        )
        if var_part is not None:
            ext = list(var_part.indexes["name"])
            m.add_constraints(
                x.sel(name=ext) - cap.sel(name=ext) * var_part <= 0,
                name=f"{tag}-{short}-ext",
            )
            rows += len(sns) * len(ext)
        if len(const):
            fixed = list(const.indexes["name"])
            m.add_constraints(
                x.sel(name=fixed) <= cap.sel(name=fixed) * const,
                name=f"{tag}-{short}-fix",
            )
            rows += len(sns) * len(fixed)
        return x

    for s in scenarios:
        tag = f"{PREFIX}-{s.name}"
        on = reaching(n, sns, s, critical_loads)
        supply = []
        terms = []

        gens = [g for g in base["Generator"] if g not in s.lost("Generator")]
        if gens:
            pmax = _dense(n, "Generator", "p_max_pu", sns, gens) * on["Generator"][gens]
            pmax = frame(pmax, gens)
            p = bounded(tag, "Generator", gens, pmax, "p")
            supply.append(p.sum("name"))
            terms.append(
                (
                    p * frame(_dense(n, "Generator", "marginal_cost", sns, gens), gens)
                ).sum("name")
            )

        units = [u for u in base["StorageUnit"] if u not in s.lost("StorageUnit")]
        if units:
            pmax = _dense(n, "StorageUnit", "p_max_pu", sns, units)
            pmax = frame(pmax * on["StorageUnit"][units], units)
            d = bounded(tag, "StorageUnit", units, pmax, "d")
            eff = frame(
                _dense(n, "StorageUnit", "efficiency_dispatch", sns, units), units
            )
            soc = m.variables["StorageUnit-state_of_charge"].sel(name=units)
            m.add_constraints(d * (s.duration_h / eff) - soc <= 0, name=f"{tag}-d-soc")
            rows += len(sns) * len(units)
            supply.append(d.sum("name"))
            terms.append(
                (
                    d
                    * frame(
                        _dense(n, "StorageUnit", "marginal_cost", sns, units), units
                    )
                ).sum("name")
            )

        links = [x for x in base["Link"] if x not in s.lost("Link")]
        if links:
            cap = _dense(n, "Link", "p_max_pu", sns, links) * _dense(
                n, "Link", "efficiency", sns, links
            )
            cap = cap * on["Link"][links]
            i = bounded(tag, "Link", links, frame(cap, links), "i")
            # A connection schedule holds in the emergency too, in MW into the link (i is what comes out).
            eta = _dense(n, "Link", "efficiency", sns, links)
            for link, members, e in scheduled_groups(n, sns):
                left = [x for x in members if x in links]
                if left:
                    m.add_constraints(
                        (i.sel(name=left) / frame(eta, links).sel(name=left)).sum(
                            "name"
                        )
                        <= frame(
                            e.reindex(sns).fillna(np.inf).to_frame(link), [link]
                        ).sel(name=link, drop=True),
                        name=f"{tag}-i-{link}-schedule",
                    )
                    rows += len(sns)
            supply.append(i.sum("name"))
            terms.append((i * frame(_import_price(n, sns, links), links)).sum("name"))

        shed = m.add_variables(lower=0.0, coords=[coord], name=f"{tag}-shed")
        lhs = shed
        for part in supply:
            lhs = lhs + part
        m.add_constraints(lhs == demand, name=f"{tag}-balance")
        rows += len(sns)
        terms.append(shed * float(voll))
        expr = terms[0]
        for t in terms[1:]:
            expr = expr + t
        cost = cost + (expr * (w_da * s.weight)).sum()
    m.objective += cost
    return rows


def wrap(network, user_fn, scenarios, *, critical_loads, voll, log_queue=None):
    """``extra_functionality`` that runs ``user_fn`` then adds stage 2; ``user_fn`` itself when no scenario.

    The shape of ``scuc._wrap_with_scuc(network, user_fn, cfg, log_queue)``, with the scenarios, critical loads
    and voll passed directly: the ``SolverConfig`` field that will carry them comes with the wiring slice.
    Refuses invalid inputs (``ContingencyDispatchError``) here, before any build.
    """
    if not scenarios:
        return user_fn
    check(network, scenarios, critical_loads, voll)

    def wrapped(n, snapshots):
        check(n, scenarios, critical_loads, voll)
        if user_fn is not None:
            user_fn(n, snapshots)
        rows = add_rows(
            n, snapshots, scenarios, critical_loads=critical_loads, voll=voll
        )
        _safe_log(
            log_queue, f"{LABEL}: {len(scenarios)} scenario(s), {rows} row(s) added."
        )

    return wrapped


COVERED_RTOL = 1e-6


def covered(shed_mwh: float, annual_mwh: float) -> bool:
    """A scenario is covered when its shed is solver noise: at most ``COVERED_RTOL`` of the critical energy
    (or of 1 MWh when there is none)."""
    return shed_mwh <= COVERED_RTOL * max(annual_mwh, 1.0)


def _solution(n, name) -> pd.DataFrame | None:
    m = n.model
    if name not in m.variables:
        return None
    return m.variables[name].solution.to_pandas()


# ── Dispatch series (DC 27 PR1) ───────────────────────────────────────────────
# Each event's stage-2 dispatch by carrier per snapshot, for the "normal day, bad day" charts. An event stores at
# most `dispatch_budget(n_events)` values (series × snapshots): MAX_DISPATCH_POINTS, and MAX_DISPATCH_POINTS_RECORD
# shared among the events. Above it the contiguous window with the most shed (then cost, then earliest) inside one
# investment period is kept (a covered event's shed is solver noise, so its window goes by the supply cost alone), with the true snapshot count beside it (ruling #1353). When even one snapshot of
# every series is over the budget, no snapshot is kept (shown 0): the bound is never broken.
MAX_DISPATCH_POINTS = 5000
MAX_DISPATCH_POINTS_RECORD = 100_000
UNSPECIFIED_CARRIER = "unspecified"
DISPATCH_KINDS = ("generator", "storage", "import", "shed")
DISPATCH_NOTE = (
    "Rows are the model's snapshots in order; with weighted or representative snapshots they are not "
    "chronological hours. Import is the MW delivered at the site. A window never spans investment periods."
)


def dispatch_budget(n_events: int) -> int:
    """The values one event may store."""
    return min(MAX_DISPATCH_POINTS, MAX_DISPATCH_POINTS_RECORD // max(1, int(n_events)))


def snapshot_labels(sns) -> list[str]:
    """Snapshot labels as text: ISO timestamps, and ``<period>|<timestamp>`` for a multi-period index."""

    def one(x) -> str:
        return x.isoformat() if isinstance(x, pd.Timestamp) else str(x)

    if isinstance(sns, pd.MultiIndex):
        return ["|".join(one(v) for v in t) for t in sns]
    return [one(x) for x in sns]


def carrier_label(x) -> str:
    """A unit's carrier as a series label: blank, None, NaN or anything but text reads ``unspecified``."""
    return (
        (x.strip() or UNSPECIFIED_CARRIER)
        if isinstance(x, str)
        else UNSPECIFIED_CARRIER
    )


def worst_window(shed, cost, k: int, groups=None) -> int:
    """Start of the ``k`` contiguous snapshots with the most shed, then the most cost, the earliest on a tie.
    Sums within ``COVERED_RTOL`` of the largest tie (rounding, solver noise), and an unknown value adds nothing.
    With ``groups`` (the investment period of each snapshot) a window lies inside one group; 0 when none fits."""
    k = max(1, min(int(k), len(shed)))
    ones = np.ones(k)
    best = np.arange(len(shed) - k + 1)
    if groups is not None:
        g = np.asarray(groups)
        best = best[g[: len(best)] == g[k - 1 :]]
    if not len(best):
        return 0
    for values in (shed, cost):
        sums = np.convolve(np.nan_to_num(np.asarray(values, float)), ones, "valid")
        sums = sums[best]
        best = best[sums >= sums.max() - COVERED_RTOL * np.abs(sums).max()]
    return int(best[0])


def _by_carrier(n, comp: str, sol, sns) -> list[tuple[str, np.ndarray]]:
    """A stage-2 solution summed by its units' carrier, carriers sorted. Only the solution's own columns count,
    so a unit the event lost never appears. A unit's unknown value leaves its carrier unknown (NaN) there."""
    if sol is None or not len(sol.columns):
        return []
    carriers = n.components[comp].static["carrier"]
    labels = np.asarray([carrier_label(carriers.get(c)) for c in sol.columns])
    mw = sol.reindex(sns).to_numpy(dtype=float)
    return [(str(c), mw[:, labels == c].sum(axis=1)) for c in sorted(set(labels))]


def _dispatch(
    n, sns, w, cost, p, d, i, shed, budget: int, *, noise: bool = False
) -> dict[str, Any]:
    """One event's stored series. ``noise``: its shed is solver noise, stored as solved but not ranked on."""
    series = [("generator", c, x) for c, x in _by_carrier(n, "Generator", p, sns)]
    series += [("storage", c, x) for c, x in _by_carrier(n, "StorageUnit", d, sns)]
    if i is not None and len(i.columns):
        series.append(
            ("import", "import", i.reindex(sns).to_numpy(dtype=float).sum(axis=1))
        )
    series.append(("shed", "shed", shed.to_numpy(dtype=float)))
    total = len(sns)
    rank = 0.0 * shed if noise else shed
    periods = sns.get_level_values(0) if isinstance(sns, pd.MultiIndex) else None
    k = min(total, budget // len(series))
    start, period = 0, None
    if 0 < k < total:
        if periods is not None:
            k = min(k, int(pd.Series(periods).value_counts().max()))
        start = worst_window((w * rank).to_numpy(), (w * cost).to_numpy(), k, periods)
        period = None if periods is None else str(periods[start])
    cut = slice(start, start + k)
    return {
        "snapshots": snapshot_labels(sns)[cut],
        "series": [
            {
                "kind": kind,
                "carrier": c,
                "mw": [None if np.isnan(v) else float(v) for v in x[cut]],
            }
            for kind, c, x in series
        ],
        "total": total,
        "shown": k,
        "truncated": k < total,
        "period": period,
        "note": DISPATCH_NOTE,
    }


def result(n, scenarios, *, critical_loads, voll) -> dict[str, Any]:
    """Per-mode cost, expected shortfall, coverage and availability of a solved network, with the scope."""
    sns = n.snapshots
    w = n.snapshot_weightings["objective"].reindex(sns).astype(float)
    l_c = critical_demand(n, sns, critical_loads)
    annual_mwh = float((w * l_c).sum())
    objective = float(n.objective)
    per: dict[str, dict[str, Any]] = {}
    budget = dispatch_budget(len(scenarios))
    for s in scenarios:
        tag = f"{PREFIX}-{s.name}"
        cost = pd.Series(0.0, index=sns)
        p = _solution(n, f"{tag}-p")
        if p is not None:
            cost += (
                p * _dense(n, "Generator", "marginal_cost", sns, list(p.columns))
            ).sum(axis=1)
        d = _solution(n, f"{tag}-d")
        if d is not None:
            cost += (
                d * _dense(n, "StorageUnit", "marginal_cost", sns, list(d.columns))
            ).sum(axis=1)
        i = _solution(n, f"{tag}-i")
        if i is not None:
            cost += (i * _import_price(n, sns, list(i.columns))).sum(axis=1)
        shed = _solution(n, f"{tag}-shed").reindex(sns).astype(float)
        supply_cost = cost
        cost = cost + shed * float(voll)
        shed_mwh = float((w * shed).sum())
        noise = covered(shed_mwh, annual_mwh)
        rank_cost = supply_cost if noise else cost
        per[s.name] = {
            "kind": s.kind,
            "weight": s.weight,
            "cost": s.weight * float((w * cost).sum()),
            "expected_shortfall_mwh_per_yr": s.weight * shed_mwh,
            "covered": noise,
            "served_share": (1.0 - shed_mwh / annual_mwh) if annual_mwh > 0 else 1.0,
            "dispatch": _dispatch(
                n, sns, w, rank_cost, p, d, i, shed, budget, noise=noise
            ),
        }
    emergency = sum(v["cost"] for v in per.values())
    normal = objective - emergency
    # The stored total is normal + emergency, so the split adds up exactly; it equals the objective up to
    # one rounding of the subtraction above.
    total = normal + emergency
    es = sum(v["expected_shortfall_mwh_per_yr"] for v in per.values())
    return {
        "total": total,
        "objective": objective,
        "cost": {
            "normal": normal,
            "emergency": emergency,
            **{k: v["cost"] for k, v in per.items()},
        },
        "scenarios": per,
        "expected_shortfall_mwh_per_yr": es,
        "critical_energy_mwh_per_yr": annual_mwh,
        "time_base_h": float(w.sum()),
        "availability": (1.0 - es / annual_mwh) if annual_mwh > 0 else 1.0,
        "scope": {
            "coverage": (
                "economic: a scenario is covered only while its share of the year × weighted hours × voll "
                "exceeds the avoided capacity and running cost"
            ),
            "normal_stage": "costed for the full year; event hours are costed on top of normal operation",
            "network": "copper plate: no network flows in the corrective dispatch",
            "time_base": "energy figures are over time_base_h; per year only when it is 8760 h",
            "not_modelled_not_credited": not_modelled(n),
        },
    }


# ── Scenario builders (DC 26 PR2) ─────────────────────────────────────────────
# Each fills a scenario's ``outaged`` set from the network and nothing else (G11: ``kind`` stays a label).
# An entry's own ``outaged`` list wins over its kind's builder; an empty result is refused by ``issues``.


def grid_loss_outaged(n) -> tuple[tuple[str, str], ...]:
    """Every active grid import."""
    return tuple(("Link", x) for x in participants(n)["Link"])


def largest_unit_outaged(n) -> tuple[tuple[str, str], ...]:
    """The largest participating Generator(s), sized and tied as ``scuc._largest`` does; none when every size
    is 0 (an extendable unit without a finite p_nom_max has no size before the solve)."""
    from services.solver.scuc import _largest

    gens = participants(n)["Generator"]
    top = _largest(n.generators, gens)
    if gens and not top:
        raise ContingencyDispatchError(
            "scenario kind unit_trip: no participating generator has a size before the solve (an extendable "
            "unit is sized by a finite p_nom_max); name the unit in the entry's outaged list"
        )
    return tuple(("Generator", g) for g in top)


def fuel_interruption_outaged(n) -> tuple[tuple[str, str], ...]:
    """The participating Generators on a piped-gas carrier (``bop.fuel_kind`` is the gas supply line). Each
    participant is classified by known kind: piped gas is lost; on-site oil (``fuel_kind`` the on-site store)
    and a carrier that needs no fuel (``bop.NO_FUEL_CARRIERS``) ride through. A carrier of unknown kind is
    never taken as riding through: it is refused by name, and the entry needs an explicit ``outaged``."""
    from services.adequacy.bop import NO_FUEL_CARRIERS, fuel_kind

    gens = n.generators
    lost, unknown = [], []
    for g in participants(n)["Generator"]:
        carrier = gens.at[g, "carrier"]
        kind = fuel_kind(carrier)
        if kind == "gas_supply_line":
            lost.append(g)
        elif kind is None and str(carrier).strip().lower() not in NO_FUEL_CARRIERS:
            unknown.append(f"{g} (carrier '{carrier}')")
    if unknown:
        raise ContingencyDispatchError(
            f"scenario kind fuel_interruption: the fuel of {unknown} is not a known kind; "
            "name the outaged units in the entry's outaged list"
        )
    return tuple(("Generator", g) for g in lost)


def common_cause_terms(
    n, group, rates
) -> tuple[tuple[tuple[str, str], ...], float, float]:
    """``(outaged, frequency_per_year, duration_h)`` of a ``common_cause.CommonCauseGroup``: its members that
    take part in stage 2, f = λ_cc·8760 with λ_cc = β·mean λ, and D the mean MTTR (``common_cause._split``).
    ``rates`` maps each member to its (λ per hour, MTTR hours). A member that is not a participating
    Generator, StorageUnit or grid import, or has no rate, is refused by name."""
    group = _prune(group, _removed(n))
    allowed = participants(n)
    comp_of = {x: c for c, names in allowed.items() for x in names}
    bad = [m for m in group.members if m not in comp_of]
    if bad:
        raise ContingencyDispatchError(
            f"common cause group '{group.name}'.members: {bad} are not participating Generators, "
            "StorageUnits or grid imports of the network"
        )
    norate = [m for m in group.members if m not in rates]
    if norate or not group.members:
        raise ContingencyDispatchError(
            f"common cause group '{group.name}'.members: no failure rate for {norate or 'any member'}"
        )
    lam = [float(rates[m][0]) for m in group.members]
    mttr = [float(rates[m][1]) for m in group.members]
    f = float(group.beta) * sum(lam) / len(lam) * HOURS_PER_YEAR
    d = sum(mttr) / len(mttr)
    return tuple((comp_of[m], m) for m in group.members), f, d


ENTRY_KEYS = frozenset(
    {"kind", "frequency_per_year", "duration_h", "name", "outaged", "group"}
)

BUILDERS = {
    "grid_loss": grid_loss_outaged,
    "unit_trip": largest_unit_outaged,
    "fuel_interruption": fuel_interruption_outaged,
}


def _check_raw(i, e) -> None:
    """Shape checks for an entry that did not pass the schema (a saved file, a study compile): text where
    text belongs and (component, name) pairs, so a malformed one is refused by name, never a TypeError."""
    for key in ("kind", "name", "group"):
        if e.get(key) is not None and not isinstance(e[key], str):
            raise ContingencyDispatchError(
                f"contingency_scenarios[{i}].{key}: must be text"
            )
    out = e.get("outaged")
    if out is not None and not (
        isinstance(out, (list, tuple)) and all(_is_pair(x) for x in out)
    ):
        raise ContingencyDispatchError(
            f"contingency_scenarios[{i}].outaged: must be a list of [component, name] pairs"
        )


def scenarios_from_entries(n, entries, *, groups=(), rates=None) -> list[Scenario]:
    """The ``SolverConfig.contingency_scenarios`` entries as ``Scenario``s on ``n``. An entry is
    ``{kind, frequency_per_year, duration_h, name?, outaged?: [[component, name], ...], group?}``; ``name``
    defaults to the kind, ``outaged`` to the kind's builder. A ``common_cause`` entry names one of ``groups``
    by ``group`` and takes f and D from ``rates`` unless it sets them. Values are passed through as given:
    ``issues`` refuses what is wrong, by scenario and field."""
    gone = _removed(n)
    by_name = {g.name: g for g in groups}
    out = []
    for i, e in enumerate(entries or ()):
        if not isinstance(e, dict):
            raise ContingencyDispatchError(
                f"contingency_scenarios[{i}]: an entry is not a mapping"
            )
        extra = sorted(set(map(str, e)) - ENTRY_KEYS)
        if extra:
            raise ContingencyDispatchError(
                f"contingency_scenarios[{i}]: unknown keys {extra}"
            )
        _check_raw(i, e)
        kind = e.get("kind")
        name = e.get("name") or (
            str(e.get("group")) if kind == "common_cause" and e.get("group") else kind
        )
        f, d = e.get("frequency_per_year"), e.get("duration_h")
        explicit = e.get("outaged")
        if kind == "common_cause":
            g = by_name.get(e.get("group"))
            if g is None:
                raise ContingencyDispatchError(
                    f"scenario '{name}'.group: no common cause group named '{e.get('group')}'"
                )
            if gone and not _prune(g, gone).members:
                continue  # every member is not built in this mix: no event to cost
            outaged, gf, gd = common_cause_terms(n, g, rates or {})
            f = gf if f is None else f
            d = gd if d is None else d
        elif kind in BUILDERS and explicit is None:
            outaged = BUILDERS[kind](n)
        else:
            outaged = ()
        if (
            explicit is not None
        ):  # G11: an entry's own list wins over its kind's builder
            outaged = tuple(tuple(x) if isinstance(x, list) else x for x in explicit)
            if gone:
                built = tuple(x for x in outaged if not (_is_pair(x) and x[1] in gone))
                if outaged and not built:
                    continue  # everything it outages is not built in this mix
                outaged = built
        out.append(Scenario(str(name or ""), str(kind), tuple(outaged), f, d))
    return out


# ── Solve-chain wiring (DC 26 PR2) ────────────────────────────────────────────

META_KEY = "contingency_dispatch"
SUPPORTED_STRATEGIES = ("full",)


def common_cause_rates(n, groups) -> dict[str, tuple[float, float]]:
    """(λ per hour, MTTR) of each group member, from the network's reliability diagram (``rbd.template_rbd``,
    the model the RAM views read), after ``common_cause.split_tree`` has validated the groups against it."""
    from services.adequacy import common_cause, rbd

    if not groups:
        return {}
    gone = _removed(n)
    pruned = [_prune(g, gone) for g in groups]
    # A group the mix cut below two members is not a shared event the diagram can check; its built
    # members still need a rate. Every other group is checked whole, as on any network.
    whole = [p for p, g in zip(pruned, groups) if p is g or len(p.members) >= 2]
    try:
        model = rbd.template_rbd(n)
        common_cause.split_tree(model, whole)
    except ValueError as exc:  # CommonCauseError and the diagram's own refusals
        raise ContingencyDispatchError(f"common cause groups: {exc}") from exc
    comps = {c.name: c for c in rbd.components(model.root)}
    absent = [m for p in pruned for m in p.members if m not in comps]
    if absent:
        raise ContingencyDispatchError(
            f"common cause groups: {absent} are not in the diagram"
        )
    return {m: common_cause._rates(comps[m]) for g in pruned for m in g.members}


def resolve(
    n, entries, *, island, groups=()
) -> tuple[list[Scenario], list[str], list[dict]]:
    """``(scenarios, critical loads, common cause sources)`` for ``entries`` on ``n``. Each value from outside
    the network and the config has one reader: the critical loads the island sidecar marks
    (``island_config.load_island_config`` → ``dc_backup.critical_loads``); the groups' β and members (the RAM
    sidecar, ``ram_inputs.load_groups``), only those the entries name; and each member's λ and MTTR (the
    network's outage columns through ``rbd.template_rbd``). Pure; ``project_inputs`` reads the files. A
    project without an island sidecar is refused by name, never read as having no critical load."""
    from services.adequacy.dc_backup import critical_loads

    if island is None:
        raise ContingencyDispatchError(
            "critical_loads: the project has no island_config.json to mark its critical loads "
            "(save the project and mark them in the island settings)"
        )
    named = {
        e.get("group")
        for e in entries or ()
        if isinstance(e, dict) and e.get("kind") == "common_cause"
    }
    used = [g for g in groups if g.name in named]
    rates = common_cause_rates(n, used)
    scenarios = scenarios_from_entries(n, entries, groups=used, rates=rates)
    gone = _removed(n)
    sources = [
        {
            "group": g.name,
            "beta": g.beta,
            "members": {m: list(rates[m]) for m in g.members},
        }
        for g in (_prune(g, gone) for g in used)
        if g.members
    ]
    critical = critical_loads(island)
    if gone:
        critical = [x for x in critical if x not in gone]
    return scenarios, critical, sources


def not_built(n, entries, *, island=None, groups=()) -> list[str]:
    """The names ``entries``, their groups and the island's critical loads give that the fork's mix removed
    from ``n``, sorted; empty on any other network."""
    gone = _removed(n)
    if not gone:
        return []
    named = set()
    for e in entries or ():
        if not isinstance(e, dict):
            continue
        named |= {x[1] for x in e.get("outaged") or () if _is_pair(x)}
        if e.get("kind") == "common_cause":
            named |= {m for g in groups if g.name == e.get("group") for m in g.members}
    if island is not None:
        from services.adequacy.dc_backup import critical_loads

        named |= set(critical_loads(island))
    return sorted(named & gone)


def project_inputs(storage=None, *, groups=True):
    """``(island, groups)`` of the project in ``storage`` (default: the project being solved): its island
    sidecar and common cause groups; ``(None, ())`` when unsaved. A sidecar that cannot be read is refused by
    name, never read as empty."""
    import pathlib

    from services.adequacy.island_config import (
        SIDECAR_NAME,
        ContractError,
        load_island_config,
    )
    from services.adequacy.ram_inputs import RamInputError, load_groups

    if storage is None:
        from services.pypsa_service import PyPSAService

        ctx = PyPSAService.solve_target_context()
        storage = getattr(ctx, "storage_dir", None) if ctx is not None else None
    if not storage:
        return None, ()
    d = pathlib.Path(storage)
    try:
        island = load_island_config(d / SIDECAR_NAME)
    except ContractError as exc:
        raise ContingencyDispatchError(
            f"critical_loads: {SIDECAR_NAME} is not a valid island config: {exc}"
        ) from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise ContingencyDispatchError(
            f"critical_loads: {SIDECAR_NAME} cannot be read: {exc}"
        ) from exc
    if not groups:  # no common_cause entry: the RAM sidecar is not read
        return island, ()
    try:
        return island, tuple(load_groups(d).groups)
    except RamInputError as exc:
        raise ContingencyDispatchError(f"common cause groups: {exc}") from exc


def _needs_groups(entries) -> bool:
    return any(isinstance(e, dict) and e.get("kind") == "common_cause" for e in entries)


def fingerprint_part(n, cfg, storage) -> str | None:
    """What the input fingerprint appends for this rule: None while it is off (every digest stays
    byte-identical); else the resolved inputs as JSON, or ``invalid`` with the refusal, since the critical
    loads and the groups' rates live outside the network and the config."""
    import json

    entries = entries_of(cfg)
    if not entries:
        return None
    try:
        # An unsaved project reads no sidecar (never the solving project's): it hashes as refused.
        island, groups = (
            project_inputs(storage, groups=_needs_groups(entries))
            if storage
            else (None, ())
        )
        scenarios, critical, sources = resolve(n, entries, island=island, groups=groups)
    except ContingencyDispatchError as exc:
        return json.dumps({"invalid": str(exc)})
    return json.dumps(
        inputs_record(
            scenarios,
            critical,
            getattr(cfg, "voll", None),
            sources,
            cut_off(n, scenarios, critical),
        ),
        sort_keys=True,
    )


def entries_of(cfg) -> list:
    return list(getattr(cfg, "contingency_scenarios", None) or [])


def inputs_record(scenarios, critical, voll, sources=(), cut=None) -> dict[str, Any]:
    """The resolved inputs as plain JSON: what the fingerprint hashes and the stored record repeats. ``cut``
    (``cut_off``) only when something is: a result from before that rule then no longer matches, and no other."""
    return {
        **({"cut_off": cut} if cut else {}),
        "scenarios": [
            {
                "name": s.name,
                "kind": s.kind,
                "outaged": [list(x) for x in s.outaged],
                "frequency_per_year": s.frequency_per_year,
                "duration_h": s.duration_h,
            }
            for s in scenarios
        ],
        "critical_loads": sorted(map(str, critical)),
        "voll": voll,
        "common_cause": list(sources),
    }


def _wrap_with_contingency_dispatch(
    network, user_fn, cfg, log_queue=None, *, inputs=None
):
    """Chain stage 2 after ``user_fn`` when ``cfg.contingency_scenarios`` is set; ``user_fn`` itself when it is
    not (and a stale record from an earlier run is dropped). Refuses, before any build, invalid inputs and a
    solve strategy other than the full horizon (each rolling window would cost its own events)."""
    entries = entries_of(cfg)
    # A record is written only by finish, from this run's own inputs: an earlier run's goes now.
    if isinstance(network.meta, dict):
        network.meta.pop(META_KEY, None)
    network.__dict__.pop(PENDING_ATTR, None)
    if not entries:
        return user_fn
    strategy = str(getattr(cfg, "solve_strategy", "full") or "full")
    if strategy not in SUPPORTED_STRATEGIES:
        raise ContingencyDispatchError(
            f"contingency_scenarios: not supported with the '{strategy}' solve strategy; "
            "use the full horizon"
        )
    island, groups = (
        project_inputs(groups=_needs_groups(entries)) if inputs is None else inputs
    )
    scenarios, critical, sources = resolve(
        network, entries, island=island, groups=groups
    )
    unbuilt = not_built(network, entries, island=island, groups=groups)
    if unbuilt:
        from services.study_chain.mix import said

        _safe_log(log_queue, f"{LABEL}: {said(network, unbuilt)}.")
    voll = getattr(cfg, "voll", None)
    fn = wrap(
        network,
        user_fn,
        scenarios,
        critical_loads=critical,
        voll=voll,
        log_queue=log_queue,
    )
    cut = cut_off(network, scenarios, critical)
    for name, supplies in cut.items():
        _safe_log(
            log_queue,
            f"{LABEL}: in scenario '{name}' no open connection leads to a critical load from "
            + ", ".join(f"{x} ({h} time steps)" for x, h in supplies.items())
            + "; not counted there.",
        )
    network.__dict__[PENDING_ATTR] = inputs_record(
        scenarios, critical, voll, sources, cut
    )
    return fn


# This run's resolved inputs, held on the network object (not in n.meta, so never saved) until finish stores
# them with the result: a refused or failed solve leaves no inputs-only record.
PENDING_ATTR = "_contingency_dispatch_pending"


def finish(n) -> dict[str, Any] | None:
    """After a solve: ``result()`` with its scope disclosures, stored in ``n.meta`` next to the inputs that
    produced it, so the saved network carries both. None when the rule was off for this run or the solve has
    no stage-2 model."""
    inp = n.__dict__.pop(PENDING_ATTR, None)
    if inp is None or not isinstance(n.meta, dict):
        return None
    m = getattr(n, "model", None)
    if m is None or any(
        f"{PREFIX}-{s['name']}-shed" not in m.variables for s in inp["scenarios"]
    ):
        return None  # not this run's stage-2 model
    scenarios = [
        Scenario(
            s["name"],
            s["kind"],
            tuple(tuple(x) for x in s["outaged"]),
            s["frequency_per_year"],
            s["duration_h"],
        )
        for s in inp["scenarios"]
    ]
    rec = {
        "inputs": inp,
        "result": result(
            n, scenarios, critical_loads=inp["critical_loads"], voll=inp["voll"]
        ),
    }
    n.meta[META_KEY] = rec
    return rec
