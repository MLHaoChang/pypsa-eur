import warnings,logging; warnings.filterwarnings("ignore"); logging.disable(logging.WARNING)
import tests.conftest,sys,numpy as np,pandas as pd
from tests.test_process_uc_solve_path import _process_net,_run
from services.solver import real_starts as RS, process_uc as PU
from harness import solve_validity as V
def net(ramp,window):
    n=_process_net(load=1.0,p_min_pu=0.5,min_down_time=0,lost_cost=3000.)
    price=np.where((np.arange(24)%8)<2,5.,800.); n.generators_t.marginal_cost=pd.DataFrame({"grid":price},index=n.snapshots)
    n.links.loc["hb",["ramp_limit_up","ramp_limit_down"]]=ramp
    if window: n.meta["time_base"]="window"
    return n
def _first(answers):
    import linopy
    plain=linopy.Model.solve; left=list(answers)
    def solve(m,*a,**k):
        out=plain(m,*a,**k)
        if RS.whole_variables(m) and left and (ans:=left.pop(0)):
            if ans=="lost": m.objective._value=float("nan"); return ("ok","time_limit")
            return ("ok","time_limit")
        return out
    linopy.Model.solve=solve
    return lambda: setattr(linopy.Model,"solve",plain)
from services.adequacy import process_plan
for w in (False,True):
    r,st,state,_=_run(net(.1,w)); 
    x,sx,_,_=_run(net(.1,w),process_uc="relaxed")
    print("Q window",w,"real",st,round(r.objective,1),"relaxed",sx,round(x.objective,1),V.applied_record_of(x)["process_uc_mode"],flush=True)
    undo=_first(["lost"]); n,s,state,L=_run(net(.1,w)); undo()
    rec=V.applied_record_of(n); print("Q   fell to sizes:",s,round(n.objective,1),{k:rec.get(k) for k in("plan_method","plan_why","reached_gap","prices")},process_plan.summary(n,None)["text"])
# sized unit, window: today's sizes far from best, gap said 0
for w in (False,True):
    def sized():
        n=net(.1,w); n.links.loc["hb",["p_nom_extendable","p_nom_max","capital_cost"]]=[True,40.,2000.]; n.links.loc["hb","p_nom"]=0.; return n
    best=_run(sized())[0]; undo=_first(["lost"]); n,s,state,L=_run(sized()); undo(); rec=V.applied_record_of(n)
    print("Q sized window",w,"best",round(best.objective,1),round(best.links.p_nom_opt["hb"],2),V.applied_record_of(best).get("reached_gap"),"| after a stop",s,round(n.objective,1),round(n.links.p_nom_opt["hb"],2),{k:rec.get(k) for k in("plan_method","reached_gap","prices")},process_plan.summary(n,None)["text"])
