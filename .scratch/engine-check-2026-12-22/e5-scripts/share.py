"""A site buys half of an on-site plant's output on a contract that changes dispatch: what the solve charges and what the bill settles."""
import threading,queue,pandas as pd,pypsa
from services.solver_service import run_simulation,SolverConfig
from models.commercial import CommercialConfig
def go(share,price=80.):
    n=pypsa.Network(); n.set_snapshots(pd.date_range("2030-01-01",periods=8760,freq="h"))
    n.add("Carrier",["AC","solar","grid"]); n.add("Bus",["grid","site"],carrier="AC"); n.add("Load","l",bus="site",p_set=1.)
    n.add("Generator","mkt",bus="grid",carrier="grid",p_nom=100,marginal_cost=0.); n.add("Generator","pv",bus="site",carrier="solar",p_nom=1.,marginal_cost=0.)
    n.add("Link","poc",bus0="grid",bus1="site",carrier="AC",p_nom=10.)
    com=CommercialConfig.model_validate({"poc_link":"poc","timezone":"UTC","site_party":"site","import_tariff":{"id":"t","name":"t","jurisdiction":"DE","valid_from":"2030-01-01","items":[{"id":"e","kind":"energy","unit":"per_kwh","periods":[{"name":"all","rate":0.06}]}]},
      "contracts":[{"type":"ppa","id":"p","kind":"pay_as_produced","price":price,"tenor_years":10,"seller":"dev","buyer":"site","asset_ids":["pv"],"changes_dispatch":True,"share":share,"base_year":2030}]})
    st={}; cfg=SolverConfig(); cfg.commercial=com; r=run_simulation(cfg,n,threading.Lock(),threading.Event(),queue.SimpleQueue(),state_update=lambda **k:st.update(k))
    from services.commercial.cost_rows import commercial_cost_terms
    pv=n.generators_t.p.pv.sum(); print("share",share,r,"pv MWh",round(pv),"import",round(n.links_t.p0.poc.sum()),"objective",round(n.objective)); 
    try:
        x=commercial_cost_terms(n,com); print("  cost rows ppa",{k:v for k,v in x.items() if "ppa" in str(k)} or x.get("block",x).get("ppa_settlement") if isinstance(x,dict) else x); from services.commercial.contracts import settle,SettlementInputs; L=settle(com.contracts[0],SettlementInputs(period=None,index=n.snapshots,weights=n.snapshot_weightings.objective.values,generators=n.generators_t.p)); print("  cost rows settled by the contract",[(l.value_stream,round(l.quantity_mwh),round(l.amount)) for l in L])
    except Exception as e: print("  cost rows",type(e).__name__,str(e)[:200])
for s,p in((1.,80.),(.5,80.),(.5,50.),(.5,40.)): print("price",p); go(s,p)
