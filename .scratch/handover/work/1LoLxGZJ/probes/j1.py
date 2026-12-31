import warnings,logging; warnings.filterwarnings("ignore")
import tests.conftest
from tests.test_island_site import *
from tests.test_island_site import _behind,_with,_with_a_tank,_net,_island,_genset,_a,_p_nom,_solve,_BESS
from services.adequacy import island_survival
import copy
def isl(loss,scen,base=None):
    i=copy.deepcopy(base or _island()); r=i["requirements"]; r["island_loss_mw"]=_a(loss); 
    r["scenarios"]={"value":scen,"source":"user"} if isinstance(r.get("scenarios"),dict) else scen
    return i
print("Q req",_island()["requirements"])
print("== allowance")
from services.solver import island_site
for bus in ("one","several"):
  for scen in (["planned"],["seamless"]):
    for loss in (0.,1.):
        n=_net(max_hours=2.) if bus=="one" else _behind(1.0,max_hours=2.)
        i=_island(scenarios=tuple(scen)); i["requirements"]["values"]["island_loss_mw"]=loss
        try:
            n.optimize(solver_name="highs",extra_functionality=island_extra_functionality(i,delta_p_plus=0.)); mw=_p_nom(n)
            n.model.solver_model=None; import copy as c
            print("Q",bus,scen,"loss",loss,"battery",round(mw,3))
        except Exception as e: print("Q",bus,scen,loss,repr(e)[:300])
for loss in (0.,1.):
    i=_island(units={"crit":dict(CRIT),"g":_genset()},k=0,fuel_h=24.0); i["requirements"]["values"]["island_loss_mw"]=loss
    n=_solve(_with_a_tank(),i); print("Q fuel several loss",loss,round(n.stores.at["tank","e_nom_opt"],2),"way only",round(10/.98*24/.4,2),"both",round((10/.98+1)*24/.4,2))
