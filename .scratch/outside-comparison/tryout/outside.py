"""The outside side: the linear programme written out by hand and solved by GLPK; load flow by OpenDSS.
Nothing here imports the app, PyPSA, linopy, HiGHS or pandapower."""
import json, math
import swiglpk as g
import opendssdirect as dss
from case import *

crf = RATE / (1 - (1 + RATE) ** -YEARS)

names, costs = [], []
def col(name, cost=0.0):
    names.append(name); costs.append(cost); return len(names)
S = {k: col(f"size_{k}", CAPEX[k] * crf) for k in CAPEX}
H = range(HOURS)
pv = [col(f"pv{t}") for t in H]
gen = [col(f"gen{t}", FUEL * WEIGHT) for t in H]
ch = [col(f"ch{t}") for t in H]
dis = [col(f"dis{t}") for t in H]
soc = [col(f"soc{t}") for t in H]

rows = []  # (coefficients, type, bound)
for t in H:
    rows.append(({pv[t]: 1, gen[t]: 1, dis[t]: 1, ch[t]: -1}, g.GLP_FX, LOAD_MW[t]))
    rows.append(({pv[t]: 1, S["pv"]: -PV_PU[t]}, g.GLP_UP, 0))
    rows.append(({gen[t]: 1, S["diesel"]: -1}, g.GLP_UP, 0))
    rows.append(({ch[t]: 1, S["battery"]: -1}, g.GLP_UP, 0))
    rows.append(({dis[t]: 1, S["battery"]: -1}, g.GLP_UP, 0))
    rows.append(({soc[t]: 1, S["battery"]: -BATTERY_HOURS}, g.GLP_UP, 0))
    # state of charge, cyclic: the last hour leads back into the first
    rows.append(({soc[t]: 1, soc[t - 1]: -1, ch[t]: -BATTERY_ETA, dis[t]: 1 / BATTERY_ETA}, g.GLP_FX, 0))

rows.append(({S["pv"]: 1}, g.GLP_UP, PV_MAX_MW))
rows += [({S[k]: 1}, g.GLP_UP, MAX_MW) for k in ("diesel", "battery")]

lp = g.glp_create_prob()
g.glp_add_cols(lp, len(names))
for j, c in enumerate(costs, 1):
    g.glp_set_col_bnds(lp, j, g.GLP_LO, 0, 0); g.glp_set_obj_coef(lp, j, c)
g.glp_add_rows(lp, len(rows))
for i, (coef, kind, b) in enumerate(rows, 1):
    g.glp_set_row_bnds(lp, i, kind, b, b)
    ind, val = g.intArray(len(coef) + 1), g.doubleArray(len(coef) + 1)
    for k, (j, a) in enumerate(coef.items(), 1):
        ind[k], val[k] = j, a
    g.glp_set_mat_row(lp, i, len(coef), ind, val)
parm = g.glp_smcp(); g.glp_init_smcp(parm); parm.msg_lev = g.GLP_MSG_OFF
assert g.glp_simplex(lp, parm) == 0 and g.glp_get_status(lp) == g.GLP_OPT
g.glp_exact(lp, parm)  # finish in exact arithmetic
x = lambda j: g.glp_get_col_prim(lp, j)

sizes = {k: x(j) for k, j in S.items()}
fuel_year = sum(FUEL * WEIGHT * x(j) for j in gen)
capex = sum(CAPEX[k] * sizes[k] for k in CAPEX)
# NPV of cost, year 0 investment, years 1..N fuel: summed year by year, as in a spreadsheet
npv = -capex - sum(fuel_year / (1 + RATE) ** y for y in range(1, YEARS + 1))

# Load flow of the peak hour, fed by this side's own dispatch
t = max(H, key=lambda h: LOAD_MW[h])
q_load = LOAD_MW[t] * math.tan(math.acos(POWER_FACTOR))
inject = x(pv[t]) + x(dis[t]) - x(ch[t])
for cmd in [
    "Clear",
    f"New Circuit.f basekv={KV} pu=1.0 bus1=a phases=3 MVAsc3=1e9 MVAsc1=1e9",
    f"New Line.l bus1=a bus2=b phases=3 length={KM} units=km r1={R_OHM_KM} x1={X_OHM_KM} r0={R_OHM_KM} x0={X_OHM_KM} c1=0 c0=0",
    f"New Load.d bus1=b phases=3 kv={KV} kw={LOAD_MW[t]*1000} kvar={q_load*1000} model=1 vminpu=0.5 vmaxpu=1.5",
    f"New Load.g bus1=b phases=3 kv={KV} kw={-inject*1000} kvar=0 model=1 vminpu=0.5 vmaxpu=1.5",
    f"Set VoltageBases=[{KV}]", "CalcVoltageBases", "Set tolerance=1e-10", "Solve",
]:
    dss.Text.Command(cmd)
assert dss.Solution.Converged()
dss.Circuit.SetActiveBus("b")
flow = {"hour": t, "v_load_pu": dss.Bus.puVmagAngle()[0],
        "loss_kw": dss.Circuit.Losses()[0] / 1000, "slack_kw": -dss.Circuit.TotalPower()[0]}

out = {"cost_year": g.glp_get_obj_val(lp), "sizes": sizes, "diesel_mw": [x(j) for j in gen],
       "fuel_year": fuel_year, "capex": capex, "npv": npv, "flow": flow,
       "versions": {"glpk": g.glp_version(), "opendss": dss.Basic.Version()}}
json.dump(out, open("outside.json", "w"), indent=1)
print(json.dumps(out, indent=1))
