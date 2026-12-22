# SPDX-License-Identifier: MIT
"""A genset with a fuel curve: does the opex sensitivity reach the solve; does all of its cost reach the case?"""
import threading,queue,numpy as np,pandas as pd,pypsa,copy
from services import ic_sensitivity as I
from services.solver_service import run_simulation
from services.solver_service import SolverConfig
def net():
    n=pypsa.Network(); n.set_snapshots(pd.date_range("2030-01-01",periods=24,freq="h")); n.snapshot_weightings.loc[:]=365.
    n.add("Bus","b",carrier="AC"); n.add("Carrier",["AC","diesel"]); n.add("Load","l",bus="b",p_set=[2,2,2,2,2,2,0,0,0,0,0,0,5,5,5,5,5,5,5,5,0,0,3,3])
    n.add("Generator","g",bus="b",carrier="diesel",p_nom=6.,committable=True,p_min_pu=.2,start_up_cost=100.)
    for k,v in dict(fuel_curve_slope=2.4,fuel_curve_no_load=.2,fuel_price=80.,om_cost_per_run_hour=12.).items(): n.generators.loc["g",k]=v
    return n
def solve(n):
    st={}; cfg=SolverConfig(); r=run_simulation(cfg,n,threading.Lock(),threading.Event(),queue.SimpleQueue(),state_update=lambda **k:st.update(k)); return r,st,cfg
n=net(); print(solve(n)[0]); g=n.generators.loc["g"]; p=n.generators_t.p.g; on=n.generators_t.status.g; w=365.
print("staged marginal",g.marginal_cost,"stand by",g.stand_by_cost,"objective",n.objective+getattr(n,"objective_constant",0))
hand=dict(slope=2.4*80*p.sum()*w,noload=.2*6*80*on.sum()*w,om=12*on.sum()*w); starts=int((on.diff().fillna(on.iloc[0])>0).sum()); hand["start"]=starts*100
print("by hand",hand,"sum",sum(hand.values()),"starts",starts,"start x weight",starts*100*w)
from services.results import finance_case as F
import inspect
from services.commercial import participants as P
try:
    from services.asset_results import compute as C
except Exception as e: print(e)
print("statistics.opex",float(n.statistics.opex(groupby=False,round=0).sum()))
base=n.objective+getattr(n,"objective_constant",0)
for f in(1.15,.85):
    m=net(); solve(m); t=I.opex_step(m,[("Generator","g")],f,.07); a=m.generators.at["g","marginal_cost"]; solve(m)
    print(f"x{f}: touched {t}; marginal after the step {a:.2f}, at the solve {m.generators.at['g','marginal_cost']:.2f}; stand by {m.generators.at['g','stand_by_cost']:.2f}; objective {m.objective+getattr(m,'objective_constant',0):.0f} base {base:.0f} running costs x f {f*(sum(hand.values())-300)+73000:.0f}")
    q=net(); q.generators.loc["g","fuel_price"]*=f; q.generators.loc["g","om_cost_per_run_hour"]*=f; solve(q); print("   same step on the inputs the solve reads: objective",round(q.objective+getattr(q,"objective_constant",0)))
