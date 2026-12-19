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
scenario that does not name an import keeps it); the builders that fill the set from the network come later.

Expected shortfall ES_s = π_s · Σ_t w_t · shed_s[t] (MWh/yr). The shed variable keeps every scenario feasible:
a contingency with no feasible corrective dispatch shows up as ES_s > 0, never as an infeasible LP. Coverage is
economic: the optimiser builds for a scenario only while π_s·Σw·voll exceeds the avoided capacity and running
cost, so a low voll leaves a scenario short on purpose. The per-mode cost split is emergency_s = π_s·Σ_t w_t·(...)
read from the solved primal values, and normal = objective − Σ_s emergency_s.

Scope (disclosed in ``result``): stage 2 is a copper plate (no network flows), has no ramping or unit
commitment (the corrective dispatch is the post-event steady state), and dispatches Generators, StorageUnits
and grid-import Links only, active and on an electrical bus; Stores and other Links are not modelled and not
credited. Single-period networks only; a multi-period network is refused. Energy figures are over the time base
Σ_t w_t (``time_base_h`` in ``result``); they are per year only when that base is 8760 h.

Size: stage 2 adds scenarios × (generators + storage units + imports + 1) × snapshots variables, the +1 being
the shed. Nothing in the solve path calls this module yet; with no scenarios the LP is the network's own.
"""

from __future__ import annotations

import math
import numbers
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from services.adequacy.slack import slack_generator_mask
from services.solver.adequacy import _grid_imports
from services.solver.assumptions import _canonical_load_carrier_key
from services.solver.operating_reserve import _dense
from services.solver.runtime import _safe_log

HOURS_PER_YEAR = 8760.0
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


def _positive(x) -> bool:
    return (
        isinstance(x, numbers.Real)
        and not isinstance(x, bool)
        and math.isfinite(x)
        and x > 0
    )


def _elec_buses(n) -> set[str]:
    """Electrical buses by the canonical classifier (a blank carrier counts as electrical); PyPSA always has
    the ``carrier`` column."""
    buses = n.buses
    return {
        str(b)
        for b in buses.index
        if _canonical_load_carrier_key(buses.at[b, "carrier"]) == "electrical"
    }


def imports(n) -> list[str]:
    """The grid-import Links (``adequacy._grid_imports``), sorted."""
    return sorted(_grid_imports(n, _elec_buses(n)) or [])


def issues(n, scenarios, critical_loads, voll) -> list[str]:
    """Why these inputs cannot be co-optimised on ``n``, each naming the scenario and field; empty when they can."""
    out: list[str] = []
    if not scenarios:
        return out
    if len(getattr(n, "investment_periods", [])):
        out.append(
            "network: multi-period networks are not supported by contingency co-optimisation"
        )
    if not _positive(voll):
        out.append(f"voll: must be a finite number > 0, got {voll}")
    if isinstance(critical_loads, (str, bytes)):
        # GK A N2: a bare name would split into characters.
        out.append(f"critical_loads: a list of load names, not one string ({critical_loads!r})")
        loads = []
    else:
        loads = [str(x) for x in critical_loads or []]
        if not loads:
            out.append("critical_loads: no critical load to cover")
    missing = sorted(x for x in loads if x not in n.loads.index)
    if missing:
        out.append(f"critical_loads: not in the network: {missing}")
    elec = _elec_buses(n)
    off = sorted(
        x for x in loads if x in n.loads.index and str(n.loads.at[x, "bus"]) not in elec
    )
    if off:
        out.append(f"critical_loads: not on an electrical bus: {off}")
    allowed = {k: set(v) for k, v in participants(n).items()}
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
        if not s.name or s.name in seen:
            out.append(f"{label}.name: must be non-empty and unique")
        seen.add(s.name)
        if s.kind not in KINDS:
            out.append(f"{label}.kind: unknown '{s.kind}' (one of {', '.join(KINDS)})")
        if not s.outaged:
            out.append(f"{label}.outaged: nothing is outaged")
        for entry in s.outaged or ():
            if not (isinstance(entry, (tuple, list)) and len(entry) == 2):
                out.append(f"{label}.outaged: {entry} is not a (component, name) pair")
                continue
            comp, name = entry
            if comp not in allowed:
                out.append(
                    f"{label}.outaged: {comp} '{name}' cannot be outaged "
                    "(a Generator, StorageUnit or grid-import Link)"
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
    return out


def check(n, scenarios, critical_loads, voll) -> None:
    """Raise ``ContingencyDispatchError`` naming every problem; nothing when the inputs are valid."""
    bad = issues(n, scenarios, critical_loads, voll)
    if bad:
        raise ContingencyDispatchError("; ".join(bad))


def participants(n) -> dict[str, list[str]]:
    """The elements that may serve the critical load in stage 2 (before a scenario's outages): active, and for
    Generators and StorageUnits on an electrical bus; slack Generators and the grid behind an import excluded."""
    elec = _elec_buses(n)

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
        supply = []
        terms = []

        gens = [g for g in base["Generator"] if g not in s.lost("Generator")]
        if gens:
            pmax = frame(_dense(n, "Generator", "p_max_pu", sns, gens), gens)
            p = bounded(tag, "Generator", gens, pmax, "p")
            supply.append(p.sum("name"))
            terms.append(
                (
                    p * frame(_dense(n, "Generator", "marginal_cost", sns, gens), gens)
                ).sum("name")
            )

        units = [u for u in base["StorageUnit"] if u not in s.lost("StorageUnit")]
        if units:
            pmax = frame(_dense(n, "StorageUnit", "p_max_pu", sns, units), units)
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
            i = bounded(tag, "Link", links, frame(cap, links), "i")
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


def result(n, scenarios, *, critical_loads, voll) -> dict[str, Any]:
    """Per-mode cost, expected shortfall, coverage and availability of a solved network, with the scope."""
    sns = n.snapshots
    w = n.snapshot_weightings["objective"].reindex(sns).astype(float)
    l_c = critical_demand(n, sns, critical_loads)
    annual_mwh = float((w * l_c).sum())
    total = float(n.objective)
    per: dict[str, dict[str, Any]] = {}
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
        cost += shed * float(voll)
        shed_mwh = float((w * shed).sum())
        per[s.name] = {
            "kind": s.kind,
            "weight": s.weight,
            "cost": s.weight * float((w * cost).sum()),
            "expected_shortfall_mwh_per_yr": s.weight * shed_mwh,
            "covered": covered(shed_mwh, annual_mwh),
            "served_share": (1.0 - shed_mwh / annual_mwh) if annual_mwh > 0 else 1.0,
        }
    emergency = sum(v["cost"] for v in per.values())
    es = sum(v["expected_shortfall_mwh_per_yr"] for v in per.values())
    return {
        "total": total,
        "cost": {
            "normal": total - emergency,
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
