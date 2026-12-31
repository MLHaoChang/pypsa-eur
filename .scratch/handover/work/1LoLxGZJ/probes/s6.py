import warnings,logging; warnings.filterwarnings("ignore"); logging.disable(logging.WARNING)
import tests.conftest
from tests.test_process_uc_solve_path import _process_net,_run
from harness import solve_validity as V
def net(kind="ring",cap=20.,smin=0.):
    n=_process_net(load=1.0,min_down_time=0); n.remove("Generator","__lost_NH3")
    n.generators_t.marginal_cost=n.generators_t.marginal_cost.iloc[:0,:0]; n.generators["marginal_cost"]=50.
    n.add("Bus",["a","c"],v_nom=110.,carrier="AC"); n.buses.loc["el","v_nom"]=110.; n.generators.loc["grid","bus"]="a"
    n.add("Line",["ac","cel"],bus0=["a","c"],bus1=["c","el"],x=10.,s_nom=3.)
    if kind=="ring": n.add("Line","new",bus0="a",bus1="el",x=10.,s_nom=2.,s_nom_extendable=True,s_nom_min=smin,s_nom_max=50.,capital_cost=cap)
    if kind=="none": pass
    return n
for k,cap,smin,kw in (("none",0,0,{}),("ring",20.,0.,{}),("ring",20.,3.,{}),("ring",20.,0.,{"process_uc":"real_only"}),("ring",200.,0.,{}),("ring",200.,0.,{"process_uc":"real_only"})):
    try:
        n,st,_,L=_run(net(k,cap,smin),**kw); r=V.applied_record_of(n) or {}
        print("Q",k,cap,smin,kw,st,"obj",None if not st[0]=="ok" else round(n.objective,1),"new",(n.lines.s_nom_opt.round(2).to_dict() if st[0]=="ok" else None),"min flow on",sorted(set(n.links_t.p0.hb.round(1))) if st[0]=="ok" else None,{x:r.get(x) for x in("plan_method","plan_why","process_uc_mode","reached_gap")})
        print("  L",[l for l in L if "Process units" in l or "Impedance" in l or "ring" in l][-6:])
    except Exception as e: print("Q",k,kw,"EXC",repr(e)[:300])
