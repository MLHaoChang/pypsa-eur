# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""E1: smallest reproduction of each finding. Prints the engine's number beside the hand value.

    PYTHONPATH=pypsa-gui/backend:. python .scratch/engine-check-2026-12-22/harness/e1_findings.py
"""
import queue
import threading

import numpy as np
import pandas as pd
import pypsa

from services.cost_totals import horizon_system_cost
from services.results.curtailment import curtailment_frame
from services.solver_service import SolverConfig, run_simulation


def net(years=(5, 5), hours=24, weight=365.0):
    n = pypsa.Network()
    axis = pd.date_range("2030-01-01", periods=hours, freq="h")
    if years:
        n.set_snapshots(pd.MultiIndex.from_product([(2030, 2035), axis], names=["period", "timestep"]))
        n.investment_periods = [2030, 2035]
        for c in ("years", "objective"):
            n.investment_period_weightings[c] = [float(y) for y in years]
    else:
        n.set_snapshots(axis)
    n.snapshot_weightings.loc[:, ["objective", "generators"]] = weight
    n.add("Bus", "b", carrier="AC")
    return n


def solve(n, **kw):
    if isinstance(n.snapshots, pd.MultiIndex):
        kw["multi_investment_periods"] = True
    cfg, log = SolverConfig(**kw), queue.SimpleQueue()
    status = run_simulation(cfg, n, threading.RLock(), threading.Event(), log)
    lines = []
    while not log.empty():
        lines.append(str(log.get()))
    return cfg, status, lines


def show(name, engine, right):
    print(f">> {name}\n     engine {engine}\n     right  {right}")


def by_period(frame):
    return {int(k): round(float(v), 3) for k, v in frame.groupby(level=0).mean().items()}


for label, extra in (("retired 2020", dict(build_year=2000, lifetime=20)), ("built 2040", dict(build_year=2040, lifetime=20))):
    n = net()
    n.add("Load", "l", bus="b", p_set=10.0)
    n.add("Generator", "typed", bus="b", p_nom=20.0, marginal_cost=20.0, **extra)
    n.add("Generator", "g", bus="b", p_nom=20.0, marginal_cost=100.0)
    solve(n)
    show(f"e1-01 plant {label} runs in 2030 and 2035: cost", n.objective, 10 * 8760 * 10 * 100)

for flag in (False, True):
    n = net(years=(5, 20))
    n.add("Load", "l", bus="b", p_set=10.0)
    n.add("Generator", "g", bus="b", p_nom=50.0, marginal_cost=100.0)
    n.add("StorageUnit", "s", bus="b", p_nom=5.0, max_hours=4.0, cyclic_state_of_charge=True,
          cyclic_state_of_charge_per_period=flag)
    solve(n)
    show(f"e1-02 lossless battery, flat price, per-period cycle {flag}: cost", n.objective, 10 * 8760 * 25 * 100)

n = net()
n.add("Load", "l", bus="b", p_set=10.0)
half = pd.Series(0.5, index=n.snapshots)
n.add("Generator", "pv30", bus="b", carrier="solar", p_nom=5.0, p_max_pu=half, build_year=2030)
n.add("Generator", "pv35", bus="b", carrier="solar", p_nom=8.0, p_max_pu=half, build_year=2035)
n.add("Generator", "geo", bus="b", carrier="geothermal", p_nom=1.0, p_max_pu=0.8)
n.add("Generator", "g", bus="b", p_nom=20.0, marginal_cost=50.0)
solve(n)
cut = curtailment_frame(n)
show("e1-03 MW curtailed, plant built in 2035", by_period(cut["pv35"]), "0 in both")
show("e1-04 MW curtailed, 1 MW geothermal at its constant 80 % availability", by_period(cut["geo"]), "0 in both")

n = net(years=None)
n.add("Carrier", "gas", co2_emissions=0.2)
n.add("Load", "l", bus="b", p_set=12.0)
n.add("Generator", "g", bus="b", carrier="gas", p_nom=10.0, marginal_cost=50.0, efficiency=0.5)
cfg, _, _ = solve(n, co2_price=100.0, voll=1000.0)
show("e1-05 'Total system cost' beside the optimised cost", horizon_system_cost(n, cfg), n.objective)

n = net(years=None)
n.add("Carrier", "gas", co2_emissions=0.2)
n.add("Load", "l", bus="b", p_set=10.0)
n.add("Generator", "g", bus="b", carrier="gas", p_nom=10.0, marginal_cost=50.0,
      efficiency=pd.Series(0.5, index=n.snapshots))
solve(n, co2_price=100.0)
show("e1-06 CO2 payment with an hourly efficiency series of 50 %", n.objective - 87600 * 50, 87600 * 0.2 / 0.5 * 100)


def site(hours, start="2030-07-01"):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range(start, periods=hours, freq="h"))
    n.snapshot_weightings.loc[:, ["objective", "generators"]] = 8760 / hours
    for b in ("g", "b"):
        n.add("Bus", b, carrier="AC")
    n.add("Load", "l", bus="b", p_set=10.0)
    n.add("Generator", "grid", bus="g", p_nom=100.0, marginal_cost=50.0)
    n.add("Link", "poc", bus0="g", bus1="b", p_nom=50.0)
    return n


every = dict(name="all", rate=12.0, months=[], weekdays=[], start_hour=None, end_hour=None)
tariff = dict(poc_link="poc", timezone="UTC", import_tariff=dict(
    id="t", name="t", jurisdiction="DE", valid_from="2030-01-01",
    items=[dict(id="d", kind="demand", unit="per_kw_month", periods=[every], settlement="h")]))
n = site(168)
solve(n, commercial=tariff)
show("e1-07 yearly demand charge, 10 MW at 12 EUR/kW-month, one week weighted to a year", n.objective - 87600 * 50, 10_000 * 12 * 12)

n = net()
n.add("Load", "series", bus="b", p_set=pd.Series(10.0, index=n.snapshots))
n.add("Load", "constant", bus="b", p_set=10.0)
n.add("Generator", "g", bus="b", p_nom=100.0, marginal_cost=10.0)
_, _, log = solve(n, load_scalers_by_carrier={"electrical": {"2035": 1.5}})
show("e1-08 MW served with electrical load x1.5 in 2035", by_period(n.generators_t.p.g), "20 and 30")
print("     log   ", [x for x in log if "scaling" in x or "constant" in x.split("—")[0]])

n = net(years=(1, 1), hours=4, weight=2190.0)
n.add("Load", "l", bus="b", p_set=pd.Series([10.0] * 4 + [40.0] * 4, index=n.snapshots))
n.add("Generator", "r", bus="b", p_nom=50.0, marginal_cost=10.0, ramp_limit_up=0.1, ramp_limit_down=0.1)
n.add("Generator", "x", bus="b", p_nom=50.0, marginal_cost=200.0)
solve(n)
show("e1-09 cost with a ramp limit; each period solved alone gives the right value", n.objective, 2190 * 4 * 50 * 10)
print("     MW    ", n.generators_t.p.r.round(3).tolist())

n = net(years=None)
n.add("Load", "l", bus="b", p_set=10.0)
n.add("Generator", "g", bus="b", p_nom_extendable=True, p_nom_max=100.0, overnight_cost=1e6, lifetime=20.0)
n.add("Generator", "x", bus="b", p_nom=50.0, marginal_cost=100.0)
_, status, log = solve(n, capex_budget_per_period={"2030": 4e6}, discount_rate=0.07)
show("e1-10 MW built under a 4 MEUR budget on a single-period project", n.generators.p_nom_opt.g, 4.0)
print("     log   ", status, [x for x in log if "BUDGET" in x])

n = net(years=None)
n.add("Carrier", "beccs", co2_emissions=-0.3)
n.add("Load", "l", bus="b", p_set=10.0)
n.add("Generator", "g", bus="b", carrier="beccs", p_nom=10.0, marginal_cost=50.0)
solve(n, co2_price=100.0)
show("e1-13 cost with -0.3 t/MWh at 100 EUR/t", n.objective, f"{87600 * (50 - 30.0):.0f} if removals are paid, {87600 * 50} if not")
