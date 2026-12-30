"""The app side: the same case through the app's own solve (`run_simulation`), its NPV function and
its power-flow helper. Run from the repository root."""
import json, logging, math, pathlib, queue, sys, threading

HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[2] / "pypsa-gui" / "backend")]
logging.disable(logging.WARNING)

import pandas as pd
import pypsa
from case import *
from services.solver_service import SolverConfig, run_simulation
from services.solver.pf_seed import run_pf
from services.finance.metrics import npv

n = pypsa.Network()
n.set_snapshots(pd.date_range("2030-01-01", periods=HOURS, freq="h"))
n.snapshot_weightings["objective"] = WEIGHT
n.snapshot_weightings["generators"] = WEIGHT
n.add("Bus", "b")
n.add("Load", "d", bus="b", p_set=LOAD_MW)
common = dict(bus="b", p_nom_extendable=True, lifetime=YEARS)
n.add("Generator", "pv", p_max_pu=PV_PU, overnight_cost=CAPEX["pv"], p_nom_max=PV_MAX_MW, **common)
n.add("Generator", "diesel", marginal_cost=FUEL, p_nom_max=MAX_MW, overnight_cost=CAPEX["diesel"], **common)
n.add("StorageUnit", "battery", max_hours=BATTERY_HOURS, efficiency_store=BATTERY_ETA,
      efficiency_dispatch=BATTERY_ETA, cyclic_state_of_charge=True, p_nom_max=MAX_MW,
      overnight_cost=CAPEX["battery"], **common)

status, condition = run_simulation(SolverConfig(discount_rate=RATE), n, threading.Lock(),
                                   threading.Event(), log := queue.SimpleQueue())
assert condition == "optimal", (status, condition, [m for m in [log.get() for _ in range(log.qsize())] if "ERR" in str(m) or "rror" in str(m)][:8])

sizes = {"pv": n.generators.p_nom_opt["pv"], "diesel": n.generators.p_nom_opt["diesel"],
         "battery": n.storage_units.p_nom_opt["battery"]}
diesel = n.generators_t.p["diesel"]
fuel_year = float((diesel * FUEL * WEIGHT).sum())
capex = sum(CAPEX[k] * sizes[k] for k in CAPEX)
value = npv(RATE, [-capex] + [-fuel_year] * YEARS)

# Load flow of the peak hour, fed by the app's own dispatch
t = max(range(HOURS), key=lambda h: LOAD_MW[h])
inject = float(n.generators_t.p["pv"].iloc[t] + n.storage_units_t.p["battery"].iloc[t])
f = pypsa.Network()
f.add("Bus", "a", v_nom=KV); f.add("Bus", "b", v_nom=KV)
f.add("Line", "l", bus0="a", bus1="b", r=R_OHM_KM * KM, x=X_OHM_KM * KM, s_nom=10)
f.add("Generator", "grid", bus="a", control="Slack", p_set=float(diesel.iloc[t]))
f.add("Load", "d", bus="b", p_set=LOAD_MW[t], q_set=LOAD_MW[t] * math.tan(math.acos(POWER_FACTOR)))
f.add("Generator", "local", bus="b", control="PQ", p_set=inject)
run_pf(f, x_tol=1e-10)
flow = {"v_load_pu": float(f.buses_t.v_mag_pu["b"].iloc[0]),
        "loss_kw": float(f.lines_t.p0["l"].iloc[0] + f.lines_t.p1["l"].iloc[0]) * 1000,
        "slack_kw": float(f.generators_t.p["grid"].iloc[0]) * 1000}

out = {"cost_year": float(n.objective + (n.objective_constant or 0)), "sizes": sizes,
       "diesel_mw": diesel.tolist(), "fuel_year": fuel_year, "capex": capex, "npv": value, "flow": flow}

ref = json.loads((HERE / "outside.json").read_text())
rows = [("cost per year, EUR", "cost_year", None, ref["cost_year"] * TOL["cost_rel"])]
rows += [(f"size {k}, MW", "sizes", k, TOL["size_mw"]) for k in CAPEX]
rows += [("NPV of cost, EUR", "npv", None, abs(ref["npv"]) * TOL["npv_rel"]),
         ("load-bus voltage, pu", "flow", "v_load_pu", TOL["v_pu"]),
         ("feeder losses, kW", "flow", "loss_kw", TOL["loss_kw"]),
         ("diesel busbar output, kW", "flow", "slack_kw", TOL["slack_kw"])]
ok = True
print(f"{'figure':26}{'outside':>18}{'app':>18}{'difference':>12}{'allowed':>10}")
for label, a, b, tol in rows:
    r, m = (ref[a], out[a]) if b is None else (ref[a][b], out[a][b])
    ok &= abs(m - r) <= tol
    print(f"{label:26}{r:18.7f}{m:18.7f}{m - r:12.2e}{tol:10.2g}")
print("largest diesel hourly difference, MW:", max(abs(x - y) for x, y in zip(out["diesel_mw"], ref["diesel_mw"])))
print("ALL WITHIN" if ok else "DIFFERENCE TO EXPLAIN")
