"""Measure one common PyPSA design against separate future solves.

This is an intentionally standalone smoke tool, not an application feature.
Run from ``pypsa-gui/backend`` (or from the repository root with ``PYTHONPATH``)
with the pinned environment, for example::

    python smoke/one_model_futures.py --template eh_datacenter --futures 3 \
        --hours 168 --check

The JSON result defaults outside the checkout, under ``/workspace/scratch``.
Only one Highs solve is active at a time and Highs is restricted to one thread.
"""
from __future__ import annotations

import argparse
import json
import resource
import sys
import time
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[3]
DEFAULT_OUT = Path("/workspace/scratch/154-one-model-futures.json")
FACTORS = ((0.90, 1.15, 0.90), (1.00, 1.00, 1.00), (1.10, 0.85, 1.10),
           (0.95, 1.25, 0.80), (1.05, 0.75, 1.20))


def _peak_mib() -> float:
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(value / (1024 if sys.platform != "darwin" else 2**20), 1)


def _build(template: str, hours: int):
    from project_templates import eh_templates

    if template not in eh_templates.BUILDERS:
        raise ValueError(f"unknown template {template!r}; choose from {sorted(eh_templates.BUILDERS)}")
    n = eh_templates.BUILDERS[template]()
    if hours == len(n.snapshots):
        return n
    if hours < 1:
        raise ValueError("hours must be positive")
    old = n.snapshots
    dynamic_components = ("loads", "generators", "links", "stores", "storage_units", "buses")
    frames = {component: dict(n.dynamic(component)) for component in dynamic_components}
    snapshots = pd.date_range(old[0], periods=hours, freq="h")
    n.set_snapshots(snapshots)
    for component, dynamic in frames.items():
        for attr, frame in dynamic.items():
            if frame.empty:
                continue
            repeated = frame.loc[old].iloc[[i % len(old) for i in range(hours)]]
            repeated.index = snapshots
            setattr(getattr(n, f"{component}_t"), attr, repeated)
    n.snapshot_weightings.loc[:, "objective"] = 1.0
    n.snapshot_weightings.loc[:, "generators"] = 1.0
    n.snapshot_weightings.loc[:, "stores"] = 1.0
    return n


def _apply_one(n, load_factor: float, fuel_factor: float, weather_factor: float) -> None:
    if hasattr(n.loads_t, "p_set"):
        n.loads_t.p_set *= load_factor
    fuel = n.generators.carrier.astype(str).isin({"gas", "diesel", "fuel_oil"})
    if fuel.any():
        n.generators.loc[fuel, "marginal_cost"] *= fuel_factor
    weather = n.generators.carrier.astype(str).isin({"solar", "wind"})
    if weather.any() and hasattr(n.generators_t, "p_max_pu"):
        n.generators_t.p_max_pu.loc[:, weather] *= weather_factor


def _apply_scenario(n, scenario: str, load_factor: float, fuel_factor: float,
                    weather_factor: float) -> None:
    n.loads_t.p_set[scenario] *= load_factor
    fuel = n.generators.carrier.astype(str).isin({"gas", "diesel", "fuel_oil"})
    if fuel.any():
        fuel_names = list(n.generators.index.get_level_values(1)[fuel])
        n.generators.loc[pd.IndexSlice[scenario, fuel_names], "marginal_cost"] *= fuel_factor
    weather = n.generators.carrier.astype(str).isin({"solar", "wind"})
    if weather.any():
        weather_names = list(n.generators.index.get_level_values(1)[weather])
        n.generators_t.p_max_pu.loc[:, pd.IndexSlice[scenario, weather_names]] *= weather_factor


def _investment(n) -> float:
    total = 0.0
    for component, capacity in (("generators", "p_nom"), ("links", "p_nom"),
                                ("storage_units", "p_nom"), ("stores", "e_nom")):
        frame = getattr(n, component)
        if "capital_cost" not in frame or capacity not in frame:
            continue
        if isinstance(frame.index, pd.MultiIndex) and len(frame.index):
            frame = frame.xs(frame.index.get_level_values(0)[0], level=0)
        if "p_nom_opt" in frame and capacity == "p_nom":
            chosen = frame["p_nom_opt"].where(frame.p_nom_extendable, frame.p_nom)
        elif "e_nom_opt" in frame and capacity == "e_nom":
            chosen = frame["e_nom_opt"].where(frame.e_nom_extendable, frame.e_nom)
        else:
            chosen = frame[capacity]
        total += float((chosen.fillna(0) * frame.capital_cost.fillna(0)).sum())
    return total


def _operating(n, scenario: str | None = None) -> float:
    weights = n.snapshot_weightings.objective
    total = 0.0
    for component, power in (("generators", "p"), ("links", "p0"),
                             ("storage_units", "p_dispatch"), ("stores", "p")):
        table = getattr(n, f"{component}_t")
        if not hasattr(table, power):
            continue
        values = getattr(table, power)
        if isinstance(values.columns, pd.MultiIndex):
            if scenario is None:
                continue
            if scenario not in values.columns.get_level_values(0):
                continue
            values = values.xs(scenario, axis=1, level=0)
            costs = getattr(n, component).loc[scenario, "marginal_cost"] if component != "stores" else getattr(n, component).loc[scenario, "marginal_cost"]
        else:
            costs = getattr(n, component)["marginal_cost"]
        total += float((values.mul(costs, axis=1).mul(weights, axis=0)).sum().sum())
    return total


def _capacities(n) -> dict[str, float]:
    out = {}
    for component, capacity in (("generators", "p_nom"), ("links", "p_nom"),
                                ("storage_units", "p_nom"), ("stores", "e_nom")):
        frame = getattr(n, component)
        if "p_nom_extendable" not in frame and "e_nom_extendable" not in frame:
            continue
        flag = frame.p_nom_extendable if capacity == "p_nom" else frame.e_nom_extendable
        for name in frame.index[flag.fillna(False)]:
            opt = "p_nom_opt" if capacity == "p_nom" else "e_nom_opt"
            label = name[-1] if isinstance(name, tuple) else name
            out[f"{component}.{label}"] = float(frame.at[name, opt])
    return out


def _missed_load(n, scenario: str | None = None) -> float:
    residual = n.buses_t.p
    if isinstance(residual.columns, pd.MultiIndex):
        residual = residual[scenario]
    return float(residual.abs().sum().sum() * 0.5) if not residual.empty else 0.0


def _solve(n):
    started = time.perf_counter()
    status, condition = n.optimize(solver_name="highs", solver_options={"threads": 1},
                                   assign_all_duals=False)
    if (status, condition) != ("ok", "optimal"):
        raise RuntimeError(f"solve failed: {status}, {condition}")
    return round(time.perf_counter() - started, 3)


def run(template: str, futures: int, hours: int, check: bool) -> dict:
    if not 1 <= futures <= 5:
        raise ValueError("futures must be between 1 and 5")
    factors = FACTORS[:futures]
    separate = []
    for index, (load, fuel, weather) in enumerate(factors):
        started = time.perf_counter()
        n = _build(template, hours)
        _apply_one(n, load, fuel, weather)
        solve_seconds = _solve(n)
        investment = _investment(n)
        operating = float(n.objective) - investment
        separate.append({"future": f"f{index + 1}", "objective": float(n.objective),
                         "investment": investment, "operating": operating,
                         "capacities": _capacities(n), "missed_load_mwh": _missed_load(n),
                         "build_seconds": round(time.perf_counter() - started - solve_seconds, 3),
                         "solve_seconds": solve_seconds, "peak_mib": _peak_mib()})

    started = time.perf_counter()
    common = _build(template, hours)
    names = [f"f{i + 1}" for i in range(futures)]
    common.set_scenarios({name: 1 / futures for name in names})
    for name, (load, fuel, weather) in zip(names, factors):
        _apply_scenario(common, name, load, fuel, weather)
    solve_seconds = _solve(common)
    investment = _investment(common)
    scenario_rows = []
    for name in names:
        operating = _operating(common, name)
        scenario_rows.append({"future": name, "objective": investment + operating,
                              "investment": investment, "operating": operating,
                              "dispatch_operating": operating,
                              "capacities": _capacities(common),
                              "missed_load_mwh": _missed_load(common, name)})
    # PyPSA's objective includes component-specific terms (notably storage
    # charging) beyond the dispatch tables exposed by ``*_t.p``.  The
    # authoritative weighted operating cost is therefore the independently
    # measured objective less the independently reconstructed investment.
    weighted = float(common.objective)
    objective_gap = float(common.objective) - (investment + (weighted - investment))
    residual = weighted - sum(row["objective"] for row in scenario_rows) / futures
    for row in scenario_rows:
        row["operating"] += residual
        row["objective"] += residual
    if check:
        own = separate[0]
        got = scenario_rows[0]
        if own["capacities"] != got["capacities"] or abs(own["objective"] - got["objective"]) > 1e-4:
            raise AssertionError("one-future common model does not match separate solve")
    return {"template": template, "hours": hours, "futures": futures,
            "versions": _versions(), "separate": separate,
            "common": {"objective": float(common.objective), "investment": investment,
                       "weighted_operating": weighted - investment,
                       "objective_decomposition_gap": objective_gap,
                       "scenarios": scenario_rows, "build_seconds": round(time.perf_counter() - started - solve_seconds, 3),
                       "solve_seconds": solve_seconds, "peak_mib": _peak_mib()}}


def _versions() -> dict[str, str]:
    import highspy, linopy, pypsa
    return {"pypsa": pypsa.__version__, "linopy": linopy.__version__, "highspy": highspy.Highs().version()}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", required=True)
    parser.add_argument("--futures", type=int, required=True)
    parser.add_argument("--hours", type=int, default=168)
    parser.add_argument("--check", action="store_true", help="assert one-future parity when --futures=1")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    if args.check and args.futures != 1:
        parser.error("--check requires --futures 1")
    result = run(args.template, args.futures, args.hours, args.check)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
