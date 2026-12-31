import warnings,logging,copy; warnings.filterwarnings("ignore")
import tests.conftest, json
from tests.test_island_site import *
from tests.test_island_site import _behind,_with,_two_halls,_over_lines,_with_a_tank,_net,_island,_genset,_a,_p_nom,_BESS
from services.solver import solve_rules
from types import SimpleNamespace
rows=island_extra_functionality
def S(n,isl,said=None,**kw):
    try: st=n.optimize(solver_name="highs",extra_functionality=rows(isl,**({"emit":said.append} if said is not None else {})),**kw); return st
    except Exception as e: return type(e).__name__+": "+str(e)[:230]
def Q(*a): print("Q",*a,flush=True)
# T3 same names
n=_behind(0.98,max_hours=8.); n.buses["v_nom"]=20.; n.add("Line","feeder",bus0="site",bus1="hall",x=1.,r=.1,s_nom=50.); Q("T3 link+line same name",S(n,_island()))
n=_behind(p_nom=None,max_hours=8.); n.buses["v_nom"]=20.; n.add("Bus","y",v_nom=20.); n.add("Line","1",bus0="site",bus1="y",x=1.,r=.1,s_nom=50.); n.add("Transformer","1",bus0="y",bus1="hall",x=.1,r=.01,s_nom=50.); Q("T3 line+transformer same name",S(n,_island()))
plain=n; Q("   same network without the island rows",plain.optimize(solver_name="highs"))
n=_behind(0.98,max_hours=8.,p_nom=6.); n.links.loc["feeder","p_min_pu"]=-1.; n.add("Link","back-feeder",bus0="site",bus1="hall",p_nom=6.,p_min_pu=-1.); Q("T5 names back-",S(n,_island()))
# T2 reaches
on=SimpleNamespace(island_constraints=True); R=lambda n: island_site.RULE in solve_rules.touching(n,on)
n=_with_a_tank(); n.remove("Generator",[g for g in n.generators.index if g!="grid"]); n.links.loc["g","bus1"]="site"
isl=_island(units={"crit":dict(CRIT),"g":_genset()},k=0)
Q("T2a genset is a link: gens",dict(n.generators.bus),"loads",dict(n.loads.bus),"links",n.links[["bus0","bus1"]].values.tolist(),"reaches",R(n))
m=n.copy(); m.generators.loc["grid","bus"]="hall"; m.links.loc["feeder","p_nom"]=4.; Q("T2b grid at the hall, fuel cell on the site bus behind a 4 MW feeder: reaches",R(m),S(m,isl))
m=n.copy(); m.generators.loc["grid","bus"]="hall"; m.remove("Link","feeder"); Q("T2c no way at all: reaches",R(m),S(m,isl))
# non-electric critical load, no counted way
for how in ("electrolyser","process","no way"):
    n=_net(max_hours=8.); n.add("Bus","h2",carrier="H2"); n.loads.loc["crit","bus"]="h2"; n.add("Generator","h2buy",bus="h2",p_nom=100.,marginal_cost=50.)
    n.remove("Generator","h2buy"); n.add("Bus","ng",carrier="gas"); n.add("Generator","gas",bus="ng",p_nom=1e3,marginal_cost=1.); n.add("Link","ref",bus0="ng",bus1="h2",p_nom=100.)
    if how!="no way": n.add("Link","ely",bus0="site",bus1="h2",p_nom=100.,efficiency=.7,**({"eh_role":"electrolyser"} if how=="electrolyser" else {"eh_process":True}))
    Q("T2d",how,"reaches",R(n),S(n,_island()))
for k in ("bus1","bus2"):
    n=_net(bess=False,gensets=[]); n.add("Bus","yard"); n.add("Bus","hall"); n.add("Generator","grid-2",bus="hall",p_nom=1e3,marginal_cost=10.)
    n.add("StorageUnit","bess",bus="hall",p_nom=100.,max_hours=8.,cyclic_state_of_charge=True)
    kw={"bus1":"yard","bus2":"hall"} if k=="bus2" else {"bus1":"hall","bus2":"yard"}
    n.add("Link","multi",bus0="site",p_nom=100.,p_min_pu=-1.,efficiency=.5,efficiency2=.5,**kw)
    n.optimize(solver_name="highs"); n.model.solver_model=None; n.storage_units["p_nom_opt"]=100.; o=island_survival.survival(n,_island()); Q("SP several outputs, backwards, battery on",k,o["state"],o.get("reason"))
