# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""At the demonstration's sizes: its own rule against oemof.solph's optimum, on fuel.

Run once, by hand, in the environment of ``run_island_oemof.py``::

    python run_island_no_load.py ../published/island_case.json <inputs.csv.gz> \
        <Microgrids.py>/src <out.json>

The rule is Microgrids.py's ``sim_operation`` as published. Twice: with the
demonstration's fuel curve (0.240 l per kWh, nothing for running), and with a
no-load part of 0.02 l per hour per kW rated added, which is ours, on three
days of the year.
"""

import csv
import gzip
import json
import sys
import types
from types import SimpleNamespace

import pandas as pd
import pyomo.environ as po
from oemof import solph

SLOPE_L_PER_MWH = 240.0
NO_LOAD_L_PER_H_PER_MW = 20.0
WINDOW = (2184, 2256)  # hours of the year: three days from 1 April


def rule(case: dict, series: dict, no_load: float, src: str) -> dict:
    # the package's __init__ imports plotting (matplotlib): load the rule's module alone
    package = types.ModuleType("microgrids")
    package.__path__ = [f"{src}/microgrids"]
    sys.modules["microgrids"] = package
    from microgrids.operation import sim_operation

    sizes, b = case["notebook_sizes_mw"], case["units"]["battery"]
    renewables = {
        name: SimpleNamespace(
            production=lambda name=name: __import__("numpy").array(
                [sizes[name] * v for v in series[f"{name}_pu"]]
            )
        )
        for name in ("pv", "wind")
    }
    mg = SimpleNamespace(
        nondispatchables=renewables,
        load=__import__("numpy").array(series["load_mw"]),
        project=SimpleNamespace(timestep=1.0),
        storage=SimpleNamespace(
            energy_rated=sizes["battery"] * b["hours"],
            charge_rate=1.0,
            discharge_rate=1.0,
            SoC_min=0.0,
            SoC_ini=0.0,
            loss_factor=0.05,
        ),
        generator=SimpleNamespace(
            power_rated=sizes["diesel"],
            fuel_intercept=no_load,
            fuel_slope=SLOPE_L_PER_MWH,
        ),
    )
    stats = sim_operation(mg)
    return {
        "diesel_litres": float(stats.gen_fuel),
        "diesel_mwh": float(stats.gen_energy),
        "running_hours": float(stats.gen_hours),
        "unserved_mwh": float(stats.shed_energy),
    }


def optimum(case: dict, series: dict, no_load: float) -> dict:
    hours = len(series["load_mw"])
    index = pd.date_range("2016-01-01", periods=hours + 1, freq="h")
    es = solph.EnergySystem(timeindex=index, infer_last_interval=False)
    bus = solph.Bus("bus")
    sizes, b = case["notebook_sizes_mw"], case["units"]["battery"]
    # the objective is litres of fuel
    running = {}
    if no_load:
        running["nonconvex"] = solph.NonConvex(activity_costs=no_load * sizes["diesel"])
    diesel = solph.components.Source(
        "diesel",
        outputs={
            bus: solph.Flow(
                nominal_capacity=sizes["diesel"],
                variable_costs=SLOPE_L_PER_MWH,
                **running,
            )
        },
    )
    others = [
        solph.components.Source(
            name,
            outputs={
                bus: solph.Flow(nominal_capacity=sizes[name], max=series[f"{name}_pu"])
            },
        )
        for name in ("pv", "wind")
    ]
    load = solph.components.Sink(
        "load", inputs={bus: solph.Flow(nominal_capacity=1.0, fix=series["load_mw"])}
    )
    battery = solph.components.GenericStorage(
        "battery",
        inputs={bus: solph.Flow(nominal_capacity=sizes["battery"])},
        outputs={bus: solph.Flow(nominal_capacity=sizes["battery"])},
        nominal_capacity=sizes["battery"] * b["hours"],
        initial_storage_level=0.0,
        balanced=False,
        inflow_conversion_factor=b["efficiency_store"],
        outflow_conversion_factor=b["efficiency_dispatch"],
    )
    es.add(bus, diesel, load, battery, *others)
    model = solph.Model(es)
    solved = model.solve(
        solver="cbc", cmdline_options={"ratioGap": 1e-4, "seconds": 900}
    )
    out = solph.processing.results(model)[(diesel, bus)]["sequences"]
    flow = out["flow"].iloc[:hours]
    litres = float(po.value(model.objective))
    return {
        "diesel_litres": litres,
        "diesel_mwh": float(flow.sum()),
        "running_hours": float((flow > 1e-6).sum()),
        "litres_lower_bound": float(solved["Problem"][0]["Lower bound"]),
    }


def main(case_path: str, inputs_path: str, src: str, out_path: str) -> None:
    with open(case_path, encoding="utf-8") as fh:
        case = json.load(fh)
    with gzip.open(inputs_path, "rt") as fh:
        rows = list(csv.DictReader(fh))
    series = {k: [float(r[k]) for r in rows] for k in rows[0]}
    # commitment over the year, four weeks or one week did not solve in 900 s: the
    # compared on one weeks, both curves, the battery empty at their start
    days = {k: v[WINDOW[0] : WINDOW[1]] for k, v in series.items()}
    cases = (
        ("year_no_running_fuel", series, 0.0),
        ("three_days_no_running_fuel", days, 0.0),
        ("three_days_no_load_part", days, NO_LOAD_L_PER_H_PER_MW),
    )
    out = {"window_hours": list(WINDOW)}
    for key, data, no_load in cases:
        out[key] = {
            "rule": rule(case, data, no_load, src),
            "oemof_cbc": optimum(case, data, no_load),
        }
        print(key, json.dumps(out[key]), flush=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1)


if __name__ == "__main__":
    main(*sys.argv[1:5])
