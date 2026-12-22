import json, os, pickle, time, copyreg, types
copyreg.pickle(types.MappingProxyType, lambda m:(dict,(dict(m),)))
import tests.conftest as _c
globals().update({k: v for k, v in vars(_c).items() if not k.startswith("__")})
OUT=os.environ["OUT"]
def wait(c,url,busy):
    while True:
        r=c.get(url).json()
        if r.get("status") not in busy: return r
        time.sleep(.3)
def ctx():
    from services.pypsa_service import PyPSAService
    return [c for c in PyPSAService._contexts.values() if len(c.network.buses)][0]
def test_m(client, monkeypatch):
    from services.finance.degradation import GENERIC_LFP
    import services.results.finance_case as fc, services.finance.engine as rr
    object.__setattr__(GENERIC_LFP,"cycle_life",float(os.environ.get("CYCLE_LIFE","6000")))
    got={}
    o=fc.build_finance_case
    def b(*a,**k):
        c=o(*a,**k); got["case"]=c; return c
    monkeypatch.setattr(fc,"build_finance_case",b)
    o2=rr.run_case
    def rc(case,pack=None,**k):
        r=o2(case,pack,**k); got["pack"]=pack; got["layers"]=k.get("layers"); got["m"]=dict(r.metrics); return r
    monkeypatch.setattr(rr,"run_case",rc)
    r=client.post("/api/projects/from_template/"+os.environ.get("TID","eh_ipp_hybrid"),params={"name":"t"}); assert r.status_code in(200,201)
    for tag,mx in json.loads(os.environ.get("RUNS",'[["free",null],["none",1e-6]]')):
        n=ctx().network
        if mx is not None:
            n.storage_units.loc["bess","p_nom_max"]=mx
            if mx>1e-3: n.storage_units.loc["bess","p_nom_min"]=mx
        r=client.post("/api/simulation/run"); assert r.status_code==200,r.text
        st=wait(client,"/api/simulation/status",("running","queued"))
        assert st["status"]=="completed",st
        r=client.post("/api/results/investment_case",json={}); assert r.status_code==200,r.text
        r=wait(client,"/api/results/investment_case",("running",))
        n=ctx().network
        from services.solver.battery_wear import charged
        cfg=ctx().solver_state["solver_config"]
        from services.solver.periodized_costs import fill_periodized_cost_defaults
        rev=fill_periodized_cost_defaults(n,cfg); cc=n.storage_units.loc["bess"].to_dict(); rev()
        d=dict(status=r.get("status"),err=r.get("error"),obj=st["objective"],case=got["case"],pack=got["pack"],layers=got["layers"],m=got["m"],
          wear=charged(n),su=cc,gens=n.generators,links=n.links,links_t={k:v for k,v in n.links_t.items() if len(v.columns)},
          gens_t={k:v for k,v in n.generators_t.items() if len(v.columns)},su_t={k:v for k,v in n.storage_units_t.items() if len(v.columns)},
          meta=dict(n.meta),mp=n.buses_t.marginal_price)
        pickle.dump(d,open(f"{OUT}_{tag}.pkl","wb"))
        print(tag,st["objective"],float(n.storage_units.at["bess","p_nom_opt"]),got["m"].get("project_post_tax_npv"),got["m"].get("project_pre_tax_npv"),charged(n))
