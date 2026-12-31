import pytest,pandas as pd
from tests.test_held_reserves import site,solved,_island,H,SolverConfig  # noqa
from harness import solve_validity as V
from services.adequacy import process_plan
def with_process(grid=13.):
    n=site(20.); n.generators.at["grid","p_nom"]=grid
    n.add("Bus","nh3",carrier="NH3",unit="t"); n.add("Link","hb",bus0="site",bus1="nh3",p_nom=10.,efficiency=.5,committable=True,p_min_pu=.4,carrier="NH3")
    n.links["eh_process"]=True
    n.add("Load","offtake",bus="nh3",p_set=1.,carrier="NH3"); n.add("Store","tank",bus="nh3",e_nom=20.,e_cyclic=True,carrier="NH3")
    return n
@pytest.mark.parametrize("isl,puc,grid",[(True,"auto",13.),(True,"real_only",13.),(False,"auto",13.),(True,"auto",30.)])
def test_h(solved,isl,puc,grid,capsys):
    n=with_process(grid); st=solved(n,SolverConfig(island_constraints=isl,process_uc=puc))
    r=V.applied_record_of(n) or {}
    with capsys.disabled():
        print("\nR",isl,puc,grid,st[:3],n.meta.get(H.META_KEY),{k:r.get(k) for k in("plan_method","plan_why","reached_gap")},sorted(set(n.links_t.p0.hb.round(1))) if st[0]=="ok" else None)
        print("R   ",[l for l in st[3].splitlines() if "Process units" in l or "reserves" in l])
        try: print("R   ",{k:v for k,v in (process_plan.summary(n,None) or {}).items()})
        except Exception as e: print("R   sum",repr(e)[:200])
