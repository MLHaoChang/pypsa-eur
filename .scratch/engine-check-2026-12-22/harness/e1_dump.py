# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""E1: create a template through the API, solve it, and pickle inputs, solution and result routes.

From pypsa-gui/backend: TID=eh_h2_hub OUT=<dir>/out/eh_h2_hub.pkl PYTHONPATH=.:../.. python -m pytest -q
-p tests.conftest --rootdir=. -c pytest.ini <this file>; then run e1_independent_lp.py eh_h2_hub in <dir>.
PATCH holds Python run on `n` and `cfg` before the solve (used for `cfg.island_constraints=False`)."""
import os, json, time, pickle, copy, pytest
TID=os.environ["TID"]; OUT=os.environ["OUT"]
URLS = """/loadflow-view /run-view /cost_breakdown /objective_decomposition /economics_by_carrier /process_view /grid_risk_production /statistics /generators /storage_dispatch /store_dispatch /store_energy /storage /lines /links /lcoh /ac_pf/status /losses /carrier_kpis /renewable_fraction /operating_reserve /emissions /transformers /unit_commitment /line_duals /voltages /line_reactive /transformer_reactive /prices /price_drivers /curtailment /curtailment/by_cause /running_study /adequacy /front /reserve_margin /lost_load /co2_limit /headline_kpis /loads /asset_economics /billing /cfe_score /value_flows /energy_flows /load_shape /process_uc_check /displayed/emissions /displayed/grid_risk /displayed/flows /displayed/loadshape /displayed/curtailment /displayed/prices /displayed/capex /displayed/storage /displayed/dispatch /displayed/overview /displayed/summary /displayed/lostload /displayed/economics /displayed/products /displayed/island /displayed/grid_forming""".split()
def strip(n):
    out={"snapshots":n.snapshots.copy(),"w":n.snapshot_weightings.copy(),"periods":list(n.investment_periods),"ipw":n.investment_period_weightings.copy(),"objective":getattr(n,"objective",None),"obj_const":getattr(n,"_objective_constant",None),"meta":dict(n.meta)}
    for c in ("generators","links","storage_units","stores","loads","buses","lines","transformers","carriers","global_constraints","shunt_impedances"):
        out[c]=getattr(n,c).copy()
        d=getattr(n,c+"_t",None)
        if d is not None: out[c+"_t"]={k:d[k].copy() for k in d if len(d[k].columns)}
    return pickle.loads(pickle.dumps(out))
@pytest.mark.live_solve
def test_dump(client,session_ctx,session_state):
    def ok(r):
        assert r.status_code<300,r.text[:800]; return r.json()
    N="Measure"
    ok(client.post(f"/api/projects/from_template/{TID}",params={"name":N})); ok(client.post(f"/api/projects/{N}"))
    n=session_ctx(client).network; cfg=session_state(client).get("solver_config")
    if os.environ.get("PATCH"): exec(os.environ["PATCH"],{"n":n,"cfg":cfg})
    pre=strip(n); cfgd=copy.deepcopy(cfg)
    ok(client.post("/api/simulation/run"))
    end=time.time()+3000
    while time.time()<end:
        st=client.get("/api/simulation/status").json()
        if st.get("status") not in("running","queued"): break
        time.sleep(0.3)
    out={"st":st,"pre":pre,"cfg":{k:getattr(cfgd,k) for k in cfgd.__dataclass_fields__},"cfgd":None}
    n=session_ctx(client).network
    out["post"]=strip(n)
    import routers.results, routers.results_displayed
    res={}
    for p in URLS:
        p="/api/results"+p
        if 1:
            try:
                q=client.get(p); res[p]=q.json() if q.status_code==200 and "json" in q.headers.get("content-type","") else (q.status_code,q.text[:200])
            except Exception as e: res[p]=repr(e)[:300]
    out["res"]=res
    s=session_state(client); out["ll"]=s.get("last_lost_load"); q=s.get("log_queue"); out["log"]=[str(x) for x in (getattr(q,"_buffer",None) or getattr(q,"buffer",None) or getattr(q,"_lines",None) or [])]; out["logattrs"]=list(vars(q)) if q is not None and hasattr(q,"__dict__") else None
    pickle.dump(out,open(OUT,"wb"))
