"""One template: solve once, then the investment case with the fix and without it. TID, PATCH, LABEL, OUT."""
import json, os, time
import pytest

def keep(cases, results, case, r):
    cases.append(case); results.append(r); return r
def find(o, key):
    if isinstance(o, dict):
        if key in o: return o[key]
        o = list(o.values())
    for x in o if isinstance(o, list) else ():
        v = find(x, key)
        if v is not None: return v
def rows(c):
    f = lambda t: {l.key: l.amount for l in t.lines if l.source == "asset"}
    return None if c is None else [f(c.templates[0]), f(c.counterfactual[0]) if c.counterfactual else None]
def hand(r):
    """The LCOE rise by hand: PV of each own line's cost above the comparison site's, over PV of the energy."""
    m = r.metrics
    if m.get("lcoe_nominal_per_mwh") is None: return None
    e = sum(r.op.energy_mwh.values()); rate = r.case.inputs.cost_of_equity
    pv = lambda xs: sum(float(x) / (1 + rate) ** i for i, x in enumerate(xs))
    cf = r.op_counterfactual.lines if r.op_counterfactual is not None else {}
    names = {a.name for a in r.case.assets if a.overnight_cost}; out = {}
    for k, v in r.op.lines.items():
        p = k.split(":", 3)
        if p[0] == "asset" and len(p) == 4 and p[3] in names and k in cf:
            out[k] = pv(max(max(-x, 0.0) - max(-y, 0.0), 0.0) for x, y in zip(v, cf[k])) / pv(e)
    return {"rise": sum(out.values()), "by_line": {k: v for k, v in out.items() if v}}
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
    cases, results = [], []; run_case = E.run_case
    monkeypatch.setattr(E, "run_case", lambda case, *a, **k: keep(cases, results, case, run_case(case, *a, **k)))
    tid = os.environ["TID"]
    ok(client.post(f"/api/projects/from_template/{tid}", params={"name": "Measure"})); ok(client.post("/api/projects/Measure"))
    n, cfg = session_ctx(client).network, session_state(client).get("solver_config")
    if os.environ.get("PATCH"): exec(os.environ["PATCH"], {"n": n, "cfg": cfg})
    ok(client.post("/api/simulation/run")); st = wait("/api/simulation/status")
    n = session_ctx(client).network
    start = []
    for frame, col in (("generators", "p_nom"), ("storage_units", "p_nom"), ("stores", "e_nom"), ("links", "p_nom")):
        df = getattr(n, frame)
        for a in df.index[(df[col] > 1e-6) & df[col + "_extendable"]]:
            start.append((a, float(df.at[a, col]), float(df.at[a, col + "_opt"]), float(df.at[a, "build_year"]), str(df.at[a, "overnight_cost"]), float(df.at[a, "capital_cost"])))
    out = {"template": tid, "label": os.environ.get("LABEL", ""), "solve": st.get("status"), "objective": float(n.objective), "start_sizes": start}
    def ic():
        cases.clear(); results.clear(); q = client.post("/api/results/investment_case", json={})
        s = wait("/api/results/investment_case") if q.status_code < 300 else {"status": q.status_code, "error": q.text[:300]}
        q = client.get("/api/results/investment_case/report"); r = q.json() if q.status_code == 200 else {}
        c = cases[-1] if cases else None
        return {"status": s.get("status"), "error": s.get("error"), "npv": r.get("npv_at_wacc"), "irr": r.get("project_irr_post_tax"), "ncase": len(cases), "top": r.get("lcoe_finance_consistent_eur_per_mwh"), "proj": next((x.metrics.get("lcoe_real_per_mwh") for x in results if x.metrics.get("lcoe_nominal_per_mwh") == r.get("lcoe_finance_consistent_eur_per_mwh")), None), "all": [x.metrics.get("lcoe_nominal_per_mwh") for x in results],
                "investment": sum(a.overnight_cost or 0 for a in c.assets) if c else None, "assets": {a.name: a.overnight_cost for a in c.assets} if c else None,
                "m": {k: results[-1].metrics.get(k) for k in ("lcoe_nominal_per_mwh", "lcoe_real_per_mwh", "lcos_nominal_per_mwh")} if results else {},
                "rows": rows(c), "flags": [f for f in results[-1].flags if "lcoe" in f] if results else None}
    out["after"] = ic()
    if results: out["hand"] = hand(results[0])
    monkeypatch.setattr(FC, "_makes_electricity", lambda n, parsed: (lambda bus: True))
    out["before"] = ic()
    open(os.environ["OUT"], "a").write(json.dumps(out) + "\n")
