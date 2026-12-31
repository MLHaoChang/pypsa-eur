import warnings,logging; warnings.filterwarnings("ignore"); logging.disable(logging.WARNING)
import tests.conftest,numpy as np,pandas as pd,linopy
from tests.test_process_uc_solve_path import _process_net,_run
from harness import solve_validity as V
from services.solver import real_starts as RS, module_stages as MS
seen=[]; raw=MS._Stages.solve
def st(self):
    r=raw(self); seen.append(("stages",r,round(float(self.m.objective.value),2) if self.m.objective.value is not None else None)); return r
MS._Stages.solve=st
og=RS.solved_gap
def sg(n):
    g=og(n); seen.append(("gap",g)); return g
RS.solved_gap=sg
def net(which,ramp=.3,load=3.):
    n=_process_net(load=load,p_nom=12.,min_down_time=2)
    n.generators_t.marginal_cost["grid"]=np.random.default_rng(3).uniform(20,500,24)
    if which=="unit":
        n.links["p_nom_mod"]=0.; n.links.loc["hb",["p_nom_mod","ramp_limit_up","ramp_limit_down","min_up_time","start_up_cost","p_nom"]]=[4.,ramp,ramp,2,300.,12.]
    if which=="unitx":
        n.links.loc["hb",["p_nom_mod","ramp_limit_up","ramp_limit_down","min_up_time","start_up_cost"]]=[4.,ramp,ramp,2,300.]
        n.links.loc["hb",["p_nom_extendable","p_nom_max","capital_cost","p_nom"]]=[True,24.,30.,0.]
    if which=="gas":
        n.add("Generator","gt",bus="el",p_nom=9.,p_nom_mod=3.,committable=True,p_min_pu=.5,ramp_limit_up=ramp,ramp_limit_down=ramp,min_up_time=3,min_down_time=2,start_up_cost=100.,marginal_cost=60.,carrier="AC")
    return n
for w in("unit","unitx","gas"):
  for kw in ({},{"process_uc":"binary"}):
    seen.clear()
    try:
        n,s,_,L=_run(net(w),**kw); r=V.applied_record_of(n) or {}
        print("Q",w,kw,s,round(n.objective,2),{x:r.get(x) for x in("plan_method","plan_why","process_uc_mode","reached_gap","prices")},"meta",n.meta.get(MS.META_KEY)); print("Q   ",seen)
        print("Q   ",[l for l in L if "rocess unit" in l or "WARN" in l][-6:], "nodal price",n.buses_t.marginal_price.shape, n.buses_t.marginal_price.abs().sum().round(1).to_dict() if n.buses_t.marginal_price.size else None)
    except Exception as e:
        import traceback; print("Q",w,kw,"EXC",repr(e)[:300]); 
