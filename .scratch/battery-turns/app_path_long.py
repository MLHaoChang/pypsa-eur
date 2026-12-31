"""Scratch, not committed: a template's study through the app's own path (project from the
template, its solver settings, the Goal card's request), then the interruptions on exactly
what the study simulated."""
import json, os, sys, time
import pytest
from pathlib import Path
from tests.test_dc_load_profile import T, _stage

OUT = Path(os.environ["APP_OUT"])


@pytest.mark.parametrize("tid", os.environ["APP_TIDS"].split(","))
def test_app(client, tmp_path, monkeypatch, tmp_projects_dir, tid):
    from routers import results as R
    from services import flow_service
    from services.pypsa_service import PyPSAService
    _stage(tmp_path, monkeypatch, tid)
    src = tmp_path / tid / "solver_config.json"
    raw = json.loads(src.read_text())
    r = client.post(f"/api/projects/from_template/{tid}", params={"name": "app"}); assert r.status_code == 200, r.text
    name = r.json().get("name", "app")
    meta = client.get(f"/api/projects/{name}/eh_template").json()
    cfg = client.get("/api/simulation/solver_config").json()
    differs = {k: (raw[k], cfg.get(k)) for k in raw if raw[k] != cfg.get(k) and not isinstance(raw[k], (dict, list))}
    body = flow_service.site_card_study_body(meta, PyPSAService.get_solver_state().get("solver_config") if hasattr(PyPSAService, "get_solver_state") else None)
    if os.environ.get("APP_TARGET"):
        body.setdefault("pack_overrides", {})["target_lole_h"] = float(os.environ["APP_TARGET"])
        body["pack_overrides"]["certification_metric"] = "mc_lole"
    if os.environ.get("APP_SEED"): body.setdefault("pack_overrides", {})["mc_seed"] = int(os.environ["APP_SEED"])
    got, sims = {}, []
    from services.adequacy import enough_draws as E
    real = E.draw_plan
    def long(sim, inputs, target, **kw):
        t0 = time.time()
        res = real(sim, inputs, None, **{**kw, "cov_target": 1e-9, "bound": None, "progress": None})
        keep = {k: res.get(k) for k in ("n_samples", "lole_hours", "lole_ci", "by_period", "precise", "limit_draws")}
        (OUT / f"long-{tid}.json").write_text(json.dumps({**keep, "seconds": time.time() - t0}, default=str, indent=1))
        return real(sim, inputs, target, **kw)
    monkeypatch.setattr(E, "draw_plan", long)
    t = time.time(); r = client.post("/api/results/eh_study", json=body); assert r.status_code == 200, r.text
    while (st := client.get("/api/results/eh_study").json())["status"] == "running": time.sleep(1)
    rep = st.get("report") or {}; c = (rep.get("sections") or {}).get("certification") or {}; p = c.get("payload") or {}
    res = dict(tid=tid, body=body, status=st["status"], error=st.get("error"), voll=cfg.get("voll"), settings_differ=differs, study_s=round(time.time() - t),
               cert=dict(status=c.get("status"), note=c.get("note"), n=p.get("n_samples"), goal=p.get("goal"), target=p.get("target_lole_h"),
                         by={k: [v.get("lole_hours"), v.get("lole_ci")] for k, v in (p.get("by_period") or {}).items()}, lole=[p.get("lole_hours"), p.get("lole_ci")]))
    (OUT / f"app-{tid}.json").write_text(json.dumps(dict(res, report_goal=p.get("goal"), text=rep.get("verdict") or rep.get("headline")), default=str, indent=1))
