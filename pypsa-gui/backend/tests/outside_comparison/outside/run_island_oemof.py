# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The island case in oemof.solph 0.6.7 with CBC. Imports nothing from the app.

Run once, in an environment of its own, not by the tests::

    python run_island_oemof.py ../published/island_case.json \
        ../published/island_inputs.csv.gz ../published/island_outside.json

``size``: build sizes and dispatch of least yearly cost, no unserved demand, the
battery ending the year as full as it began. ``dispatch``: the notebook's sizes,
least diesel, the battery empty at the start and free at the end.
"""

import csv
import gzip
import json
import sys

import pandas as pd
import pyomo.environ as po
from oemof import solph


def annuity(rate: float, years: int) -> float:
    return rate / (1 - (1 + rate) ** -years)


def solve(case: dict, series: dict, fixed: dict | None) -> dict:
    hours = len(series["load_mw"])
    index = pd.date_range("2016-01-01", periods=hours + 1, freq="h")
    es = solph.EnergySystem(timeindex=index, infer_last_interval=False)
    bus = solph.Bus("bus")
    units = case["units"]

    def capacity(name):
        if fixed is not None:
            return fixed[name]
        u = units[name]
        yearly = u["capex_usd_per_mw"] * annuity(case["discount_rate"], u["life_years"])
        return solph.Investment(
            ep_costs=yearly + u["fom_usd_per_mw_year"], maximum=case["ceiling_mw"]
        )

    diesel = solph.components.Source(
        "diesel",
        outputs={
            bus: solph.Flow(
                nominal_capacity=capacity("diesel"),
                variable_costs=case["diesel_usd_per_mwh"],
            )
        },
    )
    renewables = {
        name: solph.components.Source(
            name,
            outputs={
                bus: solph.Flow(
                    nominal_capacity=capacity(name), max=series[f"{name}_pu"]
                )
            },
        )
        for name in ("pv", "wind")
    }
    load = solph.components.Sink(
        "load",
        inputs={bus: solph.Flow(nominal_capacity=1.0, fix=series["load_mw"])},
    )
    b = units["battery"]
    eta = dict(
        inflow_conversion_factor=b["efficiency_store"],
        outflow_conversion_factor=b["efficiency_dispatch"],
    )
    if fixed is None:
        battery = solph.components.GenericStorage(
            "battery",
            inputs={bus: solph.Flow(nominal_capacity=solph.Investment())},
            outputs={bus: solph.Flow(nominal_capacity=solph.Investment())},
            # the Investment is of energy: its cost per MWh is that of a MW for one hour
            nominal_capacity=capacity("battery"),
            invest_relation_input_capacity=1 / b["hours"],
            invest_relation_output_capacity=1 / b["hours"],
            balanced=True,
            **eta,
        )
    else:
        power = fixed["battery"]
        battery = solph.components.GenericStorage(
            "battery",
            inputs={bus: solph.Flow(nominal_capacity=power)},
            outputs={bus: solph.Flow(nominal_capacity=power)},
            nominal_capacity=power * b["hours"],
            initial_storage_level=0.0,
            balanced=False,
            **eta,
        )
    es.add(bus, diesel, load, battery, *renewables.values())

    model = solph.Model(es)
    model.solve(solver="cbc")
    res = solph.processing.results(model)

    def flow(a, z):
        return res[(a, z)]["sequences"]["flow"].iloc[:hours].tolist()

    out = {
        "diesel": flow(diesel, bus),
        "pv": flow(renewables["pv"], bus),
        "wind": flow(renewables["wind"], bus),
        "discharge": flow(battery, bus),
        "charge": flow(bus, battery),
    }
    figures = {
        "objective_usd": po.value(model.objective),
        "diesel_mwh": sum(out["diesel"]),
        "unserved_mwh": 0.0,
    }
    if fixed is None:
        sizes = {
            name: res[(c, bus)]["scalars"]["invest"]
            for name, c in {"diesel": diesel, **renewables}.items()
        }
        sizes["battery"] = res[(battery, None)]["scalars"]["invest"] * b["hours"] ** -1
        figures["sizes_mw"] = sizes
    return {"figures": figures, "hourly": out}


def main(case_path: str, inputs_path: str, out_path: str) -> None:
    with open(case_path, encoding="utf-8") as fh:
        case = json.load(fh)
    with gzip.open(inputs_path, "rt") as fh:
        rows = list(csv.DictReader(fh))
    series = {k: [float(r[k]) for r in rows] for k in rows[0]}

    size = solve(case, series, None)["figures"]
    run = solve(case, series, case["notebook_sizes_mw"])
    load, hourly = series["load_mw"], run["hourly"]
    hours = range(len(load))
    picks = {
        "peak_load": max(hours, key=lambda h: load[h]),
        "lowest_load": min(hours, key=lambda h: load[h]),
        # the most power leaving the generating sites over the plant busbar
        "highest_export": max(hours, key=lambda h: hourly["pv"][h] + hourly["wind"][h]),
    }
    flow_hours = {
        name: {
            "hour": h,
            "load": load[h],
            **{
                k: hourly[k][h] for k in ("diesel", "pv", "wind", "discharge", "charge")
            },
        }
        for name, h in picks.items()
    }
    from importlib.metadata import version

    out = {
        "source": "run_island_oemof.py on island_case.json and island_inputs.csv.gz",
        "versions": {p: version(p) for p in ("oemof.solph", "pyomo")},
        "solver": "CBC 2.10.11",
        "size": size,
        "dispatch": run["figures"],
        "flow_hours": flow_hours,
    }
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1)
    print(json.dumps({"size": size, "dispatch": run["figures"]}, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:4])
