import warnings,logging; warnings.filterwarnings("ignore")
import tests.conftest,pandas as pd
from tests.test_island_site import *
from tests.test_island_site import _with_a_tank,_net,_island,_genset,_behind,_BESS
for multi in (False,True):
  for build in (2030,2035):
    n=_with_a_tank(); 
    if not multi: n.loads.loc["crit","bus"]="site"
    n.add("Generator","diesel supply",bus="diesel",p_nom=1000.,marginal_cost=1.)
    n.add("Load","burner",bus="diesel",p_set=2.)
    n.add("StorageUnit","bess",bus="site",p_nom=100.,max_hours=8.,cyclic_state_of_charge=True)
    n.set_investment_periods([2030,2035]); n.investment_period_weightings[["years","objective"]]=5.
    n.links.loc["g",["build_year","lifetime"]]=build,50; n.links["lifetime"]=50.
    n.links.loc[n.links.index!="g","build_year"]=2030
    for c in (n.generators,n.stores,n.storage_units): c["lifetime"]=50.; c["build_year"]=2030
    i=_island(units={"crit":dict(CRIT),"burner":dict(CRIT),"g":_genset(),"bess":dict(_BESS)},k=0,fuel_h=4.)
    try: print("Q several" if multi else "Q one","genset from",build,n.optimize(solver_name="highs",multi_investment_periods=True,extra_functionality=island_extra_functionality(i)))
    except Exception as e: print("Q several" if multi else "Q one","genset from",build,type(e).__name__,str(e)[:300])
