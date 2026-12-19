"""Normal and emergency co-optimisation on shared capacities (DC study chain 26).

A two-stage problem in one LP. The first stage is the network's own model: the capacities (``p_nom``/``e_nom``)
and the normal dispatch over the time base, exactly as PyPSA builds it. The second stage adds, for each
contingency scenario s, a corrective dispatch of the critical load on the SAME capacity variables:

    π_s = f_s · D_s / 8760     the share of the year spent in s (an event of frequency f_s per year and
                               duration D_s hours starts at any time with equal likelihood)

    p_s[g,t] ≤ p_max_pu[g,t] · P_g           each Generator that survives s (P_g its p_nom variable, or the
                                             constant when not extendable); an outaged one has no variable
    d_s[u,t] ≤ p_max_pu[u,t] · P_u           each surviving StorageUnit's discharge
    d_s[u,t] · D_s / η_u ≤ soc[u,t]          ... sustained for D_s from the normal stage's state of charge at t,
                                             so an empty battery covers nothing and no energy is counted twice
    i_s[l,t] ≤ p_max_pu[l,t] · η_l · P_l     each surviving grid-import Link (``eh_role == "grid_import"``),
                                             delivered power
    Σ p_s + Σ d_s + Σ i_s + shed_s[t] = L_c(t)    the critical load, on a copper plate
    shed_s[t] ≥ 0

    objective += Σ_s π_s · Σ_t w_t · (Σ_g mc_g·p_s + Σ_l c_l(t)·i_s + voll·shed_s)

with w_t the objective snapshot weighting and c_l(t) = (mc_l + the cheapest marginal cost on the link's bus0)/η_l.
A Generator on the bus0 of an import link is the grid behind it: it reaches the site only through that link,
so it does not take part in the corrective dispatch on its own.

Expected shortfall ES_s = π_s · Σ_t w_t · shed_s[t] (MWh/yr). The shed variable keeps every scenario feasible:
a contingency with no feasible corrective dispatch shows up as ES_s > 0, never as an infeasible LP. The
per-mode cost split is emergency_s = π_s · Σ_t w_t · (...) read from the solved primal values, and
normal = objective − Σ_s emergency_s, so the split adds up by construction; the tests also check the normal
share against an independent hand value.

Scope of this slice (documented, not silent): stage 2 is a copper plate (no network flows), has no ramping or
unit commitment (the corrective dispatch is the post-event steady state), dispatches Generators, StorageUnits
and grid-import Links only (Stores and other Links do not take part), and supports single-period networks.
Nothing in the solve path calls this module yet; with no scenarios the LP is the network's own, unchanged.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from services.adequacy.slack import slack_generator_mask
from services.solver.operating_reserve import _dense

HOURS_PER_YEAR = 8760.0
KINDS = ("grid_loss", "unit_trip", "fuel_interruption", "common_cause")
COMPONENTS = ("Generator", "StorageUnit", "Link")
PREFIX = "Contingency"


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


def issues(n, scenarios, critical_loads, voll) -> list[str]:
    """Why these inputs cannot be co-optimised on ``n``; empty when they can."""
    out: list[str] = []
    if not scenarios:
        return out
    if getattr(n, "_multi_invest", False) or len(getattr(n, "investment_periods", [])):
        out.append("contingency co-optimisation supports single-period networks only")
    if not (isinstance(voll, (int, float)) and math.isfinite(voll) and voll > 0):
        out.append(f"voll must be a positive finite number, got {voll!r}")
    loads = [str(x) for x in critical_loads or []]
    if not loads:
        out.append("no critical load to cover")
    missing = [x for x in loads if x not in n.loads.index]
    if missing:
        out.append(f"critical loads not in the network: {sorted(missing)}")
    seen: set[str] = set()
    for s in scenarios:
        label = f"scenario {s.name!r}"
        if not s.name or s.name in seen:
            out.append(f"{label}: the name must be non-empty and unique")
        seen.add(s.name)
        if s.kind not in KINDS:
            out.append(f"{label}: unknown kind {s.kind!r} (one of {', '.join(KINDS)})")
        if not s.outaged:
            out.append(f"{label}: nothing is outaged")
        for comp, name in s.outaged:
            if comp not in COMPONENTS:
                out.append(f"{label}: {comp!r} cannot be outaged (one of {', '.join(COMPONENTS)})")
            elif name not in n.components[comp].static.index:
                out.append(f"{label}: {comp} {name!r} is not in the network")
        f, d = s.frequency_per_year, s.duration_h
        if not (math.isfinite(f) and f > 0):
            out.append(f"{label}: frequency_per_year must be > 0, got {f!r}")
        if not (math.isfinite(d) and d > 0):
            out.append(f"{label}: duration_h must be > 0, got {d!r}")
        if math.isfinite(f) and math.isfinite(d) and f * d >= HOURS_PER_YEAR:
            out.append(f"{label}: frequency × duration must stay below a year ({f * d:g} h)")
    return out


def _check(n, scenarios, critical_loads, voll) -> None:
    bad = issues(n, scenarios, critical_loads, voll)
    if bad:
        raise ValueError("; ".join(bad))


def _imports(n) -> list[str]:
    links = n.links
    if "eh_role" not in links.columns:
        return []
    return sorted(str(i) for i in links.index if str(links.at[i, "eh_role"]) == "grid_import")


def participants(n) -> dict[str, list[str]]:
    """The elements that may serve the critical load in stage 2 (before a scenario's outages)."""
    imports = _imports(n)
    grid_buses = set(n.links.loc[imports, "bus0"].astype(str)) if imports else set()
    gens = n.generators
    slack = slack_generator_mask(gens) if len(gens) else pd.Series(dtype=bool)
    keep = [
        str(g)
        for g in gens.index
        if not bool(slack.get(g, False)) and str(gens.at[g, "bus"]) not in grid_buses
    ]
    return {
        "Generator": keep,
        "StorageUnit": [str(u) for u in n.storage_units.index],
        "Link": imports,
    }


def critical_demand(n, sns, critical_loads) -> pd.Series:
    """L_c(t): the summed ``p_set`` of the critical loads."""
    return _dense(n, "Load", "p_set", sns, list(critical_loads)).sum(axis=1)


def _import_price(n, sns, links) -> pd.DataFrame:
    """c_l(t) = (mc_l + the cheapest marginal cost on bus0) / η_l, per delivered MWh."""
    mc = _dense(n, "Link", "marginal_cost", sns, links)
    eff = _dense(n, "Link", "efficiency", sns, links)
    gens = n.generators
    gmc = _dense(n, "Generator", "marginal_cost", sns, [str(g) for g in gens.index])
    out = {}
    for link in links:
        bus0 = str(n.links.at[link, "bus0"])
        behind = [str(g) for g in gens.index[gens["bus"].astype(str) == bus0]]
        upstream = gmc[behind].min(axis=1) if behind else pd.Series(0.0, index=sns)
        out[link] = (mc[link] + upstream) / eff[link]
    return pd.DataFrame(out, index=sns, columns=links)


def _capacity(m, comp: str, attr: str, n, names):
    """P per name as a linopy expression: the p_nom variable where extendable, else the constant."""
    import xarray as xr

    key = f"{comp}-{attr}"
    var = m.variables[key] if key in m.variables else None
    ext = [x for x in names if var is not None and x in var.indexes["name"]]
    fixed = [x for x in names if x not in set(ext)]
    const = xr.DataArray(
        n.components[comp].static.loc[fixed, attr].astype(float).to_numpy() if fixed else np.zeros(0),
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
    l_c = critical_demand(n, sns, critical_loads)
    base = participants(n)
    rows = 0
    cost = 0

    def frame(df: pd.DataFrame, names):
        return xr.DataArray(
            df[names].to_numpy(dtype=float),
            dims=["snapshot", "name"],
            coords={"snapshot": coord, "name": names},
        )

    for s in scenarios:
        tag = f"{PREFIX}-{s.name}"
        supply = []
        terms = []

        gens = [g for g in base["Generator"] if g not in s.lost("Generator")]
        if gens:
            pmax = frame(_dense(n, "Generator", "p_max_pu", sns, gens), gens)
            var_part, const = _capacity(m, "Generator", "p_nom", n, gens)
            p = m.add_variables(lower=0.0, coords=[coord, pd.Index(gens, name="name")], name=f"{tag}-p")
            if var_part is not None:
                ext = list(var_part.indexes["name"])
                m.add_constraints(
                    p.sel(name=ext) - pmax.sel(name=ext) * var_part <= 0, name=f"{tag}-p-ext"
                )
                rows += len(sns) * len(ext)
            if len(const):
                fixed = list(const.indexes["name"])
                m.add_constraints(
                    p.sel(name=fixed) <= pmax.sel(name=fixed) * const, name=f"{tag}-p-fix"
                )
                rows += len(sns) * len(fixed)
            supply.append(p.sum("name"))
            mc = frame(_dense(n, "Generator", "marginal_cost", sns, gens), gens)
            terms.append((p * mc).sum("name"))

        units = [u for u in base["StorageUnit"] if u not in s.lost("StorageUnit")]
        if units:
            pmax = frame(_dense(n, "StorageUnit", "p_max_pu", sns, units), units)
            eff = frame(_dense(n, "StorageUnit", "efficiency_dispatch", sns, units), units)
            var_part, const = _capacity(m, "StorageUnit", "p_nom", n, units)
            d = m.add_variables(lower=0.0, coords=[coord, pd.Index(units, name="name")], name=f"{tag}-d")
            if var_part is not None:
                ext = list(var_part.indexes["name"])
                m.add_constraints(d.sel(name=ext) - pmax.sel(name=ext) * var_part <= 0, name=f"{tag}-d-ext")
                rows += len(sns) * len(ext)
            if len(const):
                fixed = list(const.indexes["name"])
                m.add_constraints(d.sel(name=fixed) <= pmax.sel(name=fixed) * const, name=f"{tag}-d-fix")
                rows += len(sns) * len(fixed)
            soc = m.variables["StorageUnit-state_of_charge"].sel(name=units)
            m.add_constraints(d * (s.duration_h / eff) - soc <= 0, name=f"{tag}-d-soc")
            rows += len(sns) * len(units)
            supply.append(d.sum("name"))
            mc = frame(_dense(n, "StorageUnit", "marginal_cost", sns, units), units)
            terms.append((d * mc).sum("name"))

        links = [x for x in base["Link"] if x not in s.lost("Link")]
        if links:
            cap = frame(
                _dense(n, "Link", "p_max_pu", sns, links) * _dense(n, "Link", "efficiency", sns, links),
                links,
            )
            var_part, const = _capacity(m, "Link", "p_nom", n, links)
            i = m.add_variables(lower=0.0, coords=[coord, pd.Index(links, name="name")], name=f"{tag}-i")
            if var_part is not None:
                ext = list(var_part.indexes["name"])
                m.add_constraints(i.sel(name=ext) - cap.sel(name=ext) * var_part <= 0, name=f"{tag}-i-ext")
                rows += len(sns) * len(ext)
            if len(const):
                fixed = list(const.indexes["name"])
                m.add_constraints(i.sel(name=fixed) <= cap.sel(name=fixed) * const, name=f"{tag}-i-fix")
                rows += len(sns) * len(fixed)
            supply.append(i.sum("name"))
            terms.append((i * frame(_import_price(n, sns, links), links)).sum("name"))

        shed = m.add_variables(lower=0.0, coords=[coord], name=f"{tag}-shed")
        lhs = shed
        for part in supply:
            lhs = lhs + part
        demand = xr.DataArray(l_c.to_numpy(dtype=float), dims=["snapshot"], coords={"snapshot": coord})
        m.add_constraints(lhs == demand, name=f"{tag}-balance")
        rows += len(sns)
        terms.append(shed * float(voll))
        expr = terms[0]
        for t in terms[1:]:
            expr = expr + t
        cost = cost + (expr * (w_da * s.weight)).sum()
    m.objective += cost
    return rows


def wrap(user_fn, scenarios, *, critical_loads, voll):
    """``extra_functionality`` that runs ``user_fn`` then adds stage 2; ``user_fn`` itself when no scenario."""
    if not scenarios:
        return user_fn

    def wrapped(n, snapshots):
        if user_fn is not None:
            user_fn(n, snapshots)
        _check(n, scenarios, critical_loads, voll)
        add_rows(n, snapshots, scenarios, critical_loads=critical_loads, voll=voll)

    return wrapped


def _solution(n, name) -> pd.DataFrame | None:
    m = n.model
    if name not in m.variables:
        return None
    return m.variables[name].solution.to_pandas()


def result(n, scenarios, *, critical_loads, voll) -> dict[str, Any]:
    """Per-mode cost, expected shortfall and availability of a solved network."""
    sns = n.snapshots
    w = n.snapshot_weightings["objective"].reindex(sns).astype(float)
    l_c = critical_demand(n, sns, critical_loads)
    annual_mwh = float((w * l_c).sum())
    total = float(n.objective)
    base = participants(n)
    per: dict[str, dict[str, float]] = {}
    for s in scenarios:
        tag = f"{PREFIX}-{s.name}"
        cost = pd.Series(0.0, index=sns)
        p = _solution(n, f"{tag}-p")
        if p is not None:
            mc = _dense(n, "Generator", "marginal_cost", sns, list(p.columns))
            cost += (p * mc).sum(axis=1)
        d = _solution(n, f"{tag}-d")
        if d is not None:
            mc = _dense(n, "StorageUnit", "marginal_cost", sns, list(d.columns))
            cost += (d * mc).sum(axis=1)
        i = _solution(n, f"{tag}-i")
        if i is not None:
            cost += (i * _import_price(n, sns, list(i.columns))).sum(axis=1)
        shed = n.model.variables[f"{tag}-shed"].solution.to_pandas().reindex(sns).astype(float)
        cost += shed * float(voll)
        shortfall = s.weight * float((w * shed).sum())
        per[s.name] = {
            "kind": s.kind,
            "weight": s.weight,
            "cost": s.weight * float((w * cost).sum()),
            "expected_shortfall_mwh_per_yr": shortfall,
            "served_share": (1.0 - float((w * shed).sum()) / annual_mwh) if annual_mwh > 0 else 1.0,
            "participants": sum(
                len([x for x in base[c] if x not in s.lost(c)]) for c in COMPONENTS
            ),
        }
    emergency = sum(v["cost"] for v in per.values())
    es = sum(v["expected_shortfall_mwh_per_yr"] for v in per.values())
    return {
        "total": total,
        "cost": {"normal": total - emergency, "emergency": emergency, **{k: v["cost"] for k, v in per.items()}},
        "scenarios": per,
        "expected_shortfall_mwh_per_yr": es,
        "critical_energy_mwh_per_yr": annual_mwh,
        "availability": (1.0 - es / annual_mwh) if annual_mwh > 0 else 1.0,
    }
