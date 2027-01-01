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
import math
import resource
import sys
import tempfile
import time
from pathlib import Path

import pandas as pd


DEFAULT_OUT = Path(tempfile.gettempdir()) / "one-model-futures.json"
FACTORS = (
    (0.90, 1.15, 0.90),
    (1.00, 1.00, 1.00),
    (1.10, 0.85, 1.10),
    (0.95, 1.25, 0.80),
    (1.05, 0.75, 1.20),
)


def _peak_mib() -> float:
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(value / (1024 if sys.platform != "darwin" else 2**20), 1)


def _build(template: str, hours: int):
    from project_templates import eh_templates

    if template not in eh_templates.BUILDERS:
        raise ValueError(
            f"unknown template {template!r}; choose from {sorted(eh_templates.BUILDERS)}"
        )
    n = eh_templates.BUILDERS[template]()
    if hours == len(n.snapshots):
        return n
    if hours < 1:
        raise ValueError("hours must be positive")
    old = n.snapshots
    dynamic_components = (
        "loads",
        "generators",
        "links",
        "stores",
        "storage_units",
        "buses",
    )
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


def _apply_one(
    n, load_factor: float, fuel_factor: float, weather_factor: float
) -> None:
    if hasattr(n.loads_t, "p_set"):
        n.loads_t.p_set *= load_factor
    fuel = n.generators.carrier.astype(str).isin({"gas", "diesel", "fuel_oil"})
    if fuel.any():
        n.generators.loc[fuel, "marginal_cost"] *= fuel_factor
    weather = n.generators.carrier.astype(str).isin({"solar", "wind"})
    if weather.any() and hasattr(n.generators_t, "p_max_pu"):
        n.generators_t.p_max_pu.loc[:, weather] *= weather_factor


def _apply_scenario(
    n, scenario: str, load_factor: float, fuel_factor: float, weather_factor: float
) -> None:
    n.loads_t.p_set[scenario] *= load_factor
    fuel = n.generators.carrier.astype(str).isin({"gas", "diesel", "fuel_oil"})
    if fuel.any():
        fuel_names = list(n.generators.index.get_level_values(1)[fuel])
        n.generators.loc[pd.IndexSlice[scenario, fuel_names], "marginal_cost"] *= (
            fuel_factor
        )
    weather = n.generators.carrier.astype(str).isin({"solar", "wind"})
    if weather.any():
        weather_names = list(n.generators.index.get_level_values(1)[weather])
        n.generators_t.p_max_pu.loc[:, pd.IndexSlice[scenario, weather_names]] *= (
            weather_factor
        )


def _scenario_total(values, scenario: str | None) -> float:
    if "scenario" in values.dims:
        values = values.sel(scenario=scenario)
    return float(values.sum())


def _investment(n, scenario: str | None) -> float:
    """Measure priced extendable capacity from solved sizes and effective annual rates."""
    from pypsa.optimization.optimize import nominal_attrs

    total = 0.0
    for component, attribute in nominal_attrs.items():
        assets = n.components[component]
        names = assets.extendables.difference(assets.inactive_assets)
        if names.empty:
            continue
        quantities = n.model.variables[f"{component}-{attribute}"].solution.sel(
            name=names
        )
        active = assets.da.active.sel(name=names).any(dim="snapshot")
        prices = assets.periodized_cost.sel(name=names)
        total += _scenario_total(quantities * active * prices, scenario)
    return total


def _operating(n, scenario: str | None) -> float:
    """Use effective time-varying rates and dispatched quantities, not net bus flow."""
    from pypsa.optimization.optimize import lookup

    weights = n.snapshot_weightings.objective.to_xarray()
    total = 0.0
    for cost_type in (
        "marginal_cost",
        "marginal_cost_storage",
        "spill_cost",
        "marginal_cost_quadratic",
    ):
        for component, attribute in lookup.query(cost_type).index:
            assets = n.components[component]
            key = f"{component}-{attribute}"
            if key not in n.model.variables or cost_type not in assets.static:
                continue
            quantities = n.model.variables[key].solution
            rates = assets.da[cost_type].sel(name=quantities.coords["name"].values)
            if cost_type == "marginal_cost_quadratic":
                quantities = quantities**2
            total += _scenario_total(quantities * rates * weights, scenario)
    return total


def _capacities(n) -> dict[str, float]:
    from pypsa.optimization.optimize import nominal_attrs

    capacities = {}
    for component, attribute in nominal_attrs.items():
        assets = n.components[component]
        frame = assets.static
        flag = f"{attribute}_extendable"
        if frame.empty or flag not in frame:
            continue
        for label, value in frame.loc[frame[flag], f"{attribute}_opt"].items():
            name = label[-1] if isinstance(label, tuple) else label
            key = f"{component}.{name}"
            previous = capacities.setdefault(key, float(value))
            if not math.isclose(previous, value, rel_tol=1e-8, abs_tol=1e-6):
                raise AssertionError(f"capacity for {key} differs across futures")
    return capacities


def _missed_load(n, scenario: str | None) -> tuple[float | None, str]:
    """Measure load shedding where modeled. Otherwise distinguish balance from shedding."""
    frame = n.generators if scenario is None else n.generators.xs(scenario, level=0)
    pattern = r"(?:^|[_ -])(?:shed|shedding|unserved|ens)(?:[_ -]|$)"
    carriers = frame.carrier.astype(str).str.lower().str.contains(pattern, regex=True)
    names = frame.index[
        carriers | frame.index.str.lower().str.contains(pattern, regex=True)
    ]
    if names.empty:
        return 0.0, "no shedding modeled; fixed load is balanced"
    dispatch = n.generators_t.p
    if scenario is not None:
        dispatch = dispatch.xs(scenario, axis=1, level=0)
    if not names.isin(dispatch.columns).all():
        return None, "missing solved load-shedding dispatch"
    hours = n.snapshot_weightings.generators
    energy = dispatch.loc[:, names].clip(lower=0).mul(hours, axis=0)
    return float(energy.sum().sum()), "load-shedding generator dispatch"


def _solve(n):
    if len(n.investment_periods) or any(
        frame.committable.any() for frame in (n.generators, n.links)
    ):
        raise ValueError("cost verification needs a single-period continuous template")
    started = time.perf_counter()
    status, condition = n.optimize(
        solver_name="highs",
        solver_options={"threads": 1},
        assign_all_duals=False,
        include_objective_constant=False,
    )
    if (status, condition) != ("ok", "optimal"):
        raise RuntimeError(f"solve failed: {status}, {condition}")
    return round(time.perf_counter() - started, 3)


def _measure(n, scenario: str | None) -> dict:
    investment, operating = _investment(n, scenario), _operating(n, scenario)
    missed, basis = _missed_load(n, scenario)
    return {
        "future": scenario,
        "objective": investment + operating,
        "investment": investment,
        "operating": operating,
        "capacities": _capacities(n),
        "missed_load_mwh": missed,
        "missed_load_basis": basis,
    }


def _objective_gap(actual, independent):
    if not math.isclose(actual, independent, rel_tol=1e-8, abs_tol=1e-3):
        raise ValueError(
            f"cost breakdown {independent:.6f} does not match the solver objective {actual:.6f}"
        )
    return actual - independent


def run(template: str, futures: int, hours: int, check: bool) -> dict:
    if not 1 <= futures <= 5:
        raise ValueError("futures must be between 1 and 5")
    if check and futures != 1:
        raise ValueError("parity check requires exactly one future")
    factors = FACTORS[:futures]
    names = [f"f{i + 1}" for i in range(futures)]
    separate = []
    for name, factors_i in zip(names, factors, strict=True):
        started = time.perf_counter()
        n = _build(template, hours)
        _apply_one(n, *factors_i)
        build_seconds = round(time.perf_counter() - started, 3)
        solve_seconds = _solve(n)
        measured = _measure(n, None)
        objective_gap = _objective_gap(float(n.objective), measured["objective"])
        separate.append(
            {
                **measured,
                "future": name,
                "solver_objective": float(n.objective),
                "objective_decomposition_gap": objective_gap,
                "build_seconds": build_seconds,
                "solve_seconds": solve_seconds,
                "peak_mib": _peak_mib(),
            }
        )

    started = time.perf_counter()
    common = _build(template, hours)
    common.set_scenarios(dict.fromkeys(names, 1 / futures))
    for name, factors_i in zip(names, factors, strict=True):
        _apply_scenario(common, name, *factors_i)
    build_seconds = round(time.perf_counter() - started, 3)
    solve_seconds = _solve(common)
    rows = [_measure(common, name) for name in names]
    weights = common.scenario_weightings["weight"]
    investment = math.fsum(row["investment"] * weights[row["future"]] for row in rows)
    operating = math.fsum(row["operating"] * weights[row["future"]] for row in rows)
    objective = float(common.objective)
    objective_gap = _objective_gap(objective, investment + operating)
    for row, alone in zip(rows, separate, strict=True):
        row["premium"] = row["objective"] - alone["objective"]
    if check:
        first = separate[0]["capacities"]
        second = rows[0]["capacities"]
        if first.keys() != second.keys() or any(
            not math.isclose(first[key], second[key], rel_tol=1e-8, abs_tol=1e-6)
            for key in first
        ):
            raise AssertionError(
                "one-future common capacities do not match separate solve"
            )
        _objective_gap(objective, separate[0]["solver_objective"])
    return {
        "template": template,
        "hours": hours,
        "futures": futures,
        "versions": _versions(),
        "separate": separate,
        "common": {
            "objective": objective,
            "investment": investment,
            "weighted_operating": operating,
            "objective_decomposition_gap": objective_gap,
            "scenarios": rows,
            "build_seconds": build_seconds,
            "solve_seconds": solve_seconds,
            "peak_mib": _peak_mib(),
        },
    }


def _versions() -> dict[str, str]:
    import highspy
    import linopy
    import pypsa

    return {
        "pypsa": pypsa.__version__,
        "linopy": linopy.__version__,
        "highspy": highspy.Highs().version(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", required=True)
    parser.add_argument("--futures", type=int, required=True)
    parser.add_argument("--hours", type=int, default=168)
    parser.add_argument(
        "--check", action="store_true", help="assert one-future parity when --futures=1"
    )
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    if args.check and args.futures != 1:
        parser.error("--check requires --futures 1")
    result = run(args.template, args.futures, args.hours, args.check)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    print("Future   Separate cost    Common cost     Premium     Missed MWh")
    for separate, common in zip(
        result["separate"], result["common"]["scenarios"], strict=True
    ):
        missed = common["missed_load_mwh"]
        missed_label = "unknown" if missed is None else f"{missed:.3f}"
        print(
            f"{common['future']:>6} {separate['objective']:>15.2f} "
            f"{common['objective']:>14.2f} {common['premium']:>11.2f} "
            f"{missed_label:>14}"
        )
    print(f"JSON: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
