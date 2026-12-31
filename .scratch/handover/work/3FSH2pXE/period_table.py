"""One template: solve once, then the investment case with the fix and without it. TID, PATCH, LABEL, OUT."""
import json, os, time
import pytest

@pytest.mark.live_solve
def test_table(client, session_ctx, session_state, monkeypatch):
    def ok(r):
        assert r.status_code < 300, r.text[:800]; return r.json()
    def wait(url):
        while (st := client.get(url).json()).get("status") in ("running", "queued"): time.sleep(0.2)
        return st
    from services import site_location
    import services.finance.engine as E, services.results.finance_case as FC
    monkeypatch.setattr(site_location, "active_refusal", lambda *a, **k: None)
    monkeypatch.setattr(site_location, "refusal", lambda *a, **k: None)
    cases = []; run_case = E.run_case
    monkeypatch.setattr(E, "run_case", lambda case, *a, **k: (cases.append(case), run_case(case, *a, **k))[1])
    tid = os.environ["TID"]
    ok(client.post(f"/api/projects/from_template/{tid}", params={"name": "Measure"})); ok(client.post("/api/projects/Measure"))
    n, cfg = session_ctx(client).network, session_state(client).get("solver_config")
    if os.environ.get("PATCH"): exec(os.environ["PATCH"], {"n": n, "cfg": cfg})
    ok(client.post("/api/simulation/run")); st = wait("/api/simulation/status")
    n = session_ctx(client).network
    sizes = {}
    for frame, col in (("generators", "p_nom"), ("storage_units", "p_nom"), ("stores", "e_nom"), ("links", "p_nom")):
        df = getattr(n, frame)
        for a in df.index[df[col + "_extendable"]]:
            sizes[a] = round(float(df.at[a, col + "_opt"]), 4)
    from services import cost_totals
    try:
        from services.solver import solve_rules; rules = n.meta.get(solve_rules.META_KEY)
    except ImportError: rules = None
    out = {"template": tid, "label": os.environ.get("LABEL", ""), "solve": st.get("status"), "objective": float(n.objective), "sizes": sizes, "rules": rules,
           "sheds": float(sum(n.generators_t.p[g].sum() for g in n.generators.index if g.startswith("_voll") and g in n.generators_t.p)),
           "cost": client.get("/api/results/cost_breakdown").json().get("total"), "notes": client.get("/api/results/cost_breakdown").json().get("plan_notes")}
    def ic():
        cases.clear(); q = client.post("/api/results/investment_case", json={})
        s = wait("/api/results/investment_case") if q.status_code < 300 else {"status": q.status_code, "error": q.text[:300]}
        q = client.get("/api/results/investment_case/report"); r = q.json() if q.status_code == 200 else {}
        c = cases[-1] if cases else None
        return {"status": s.get("status"), "error": s.get("error"), "npv": r.get("npv_at_wacc"), "irr": r.get("project_irr_post_tax"), "ncase": len(cases),
                "investment": sum(a.overnight_cost or 0 for a in c.assets) if c else None, "assets": {a.name: a.overnight_cost for a in c.assets} if c else None,
                "flags": [f for f in c.flags if "start_size" in f or "baseline" in f or "counterfactual" in f] if c else None}
    out["case"] = ic(); out["case"].pop("assets", None)
    open(os.environ["OUT"], "a").write(json.dumps(out) + "\n")
