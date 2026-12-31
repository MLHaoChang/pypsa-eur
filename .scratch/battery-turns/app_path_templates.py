"""Scratch, not committed: a template's study through the app's own path (project from the
template, its solver settings, the Goal card's request), then the interruptions on exactly
what the study simulated."""
import json, os, sys, time
import pytest
from pathlib import Path
from tests.test_dc_load_profile import T, _stage
from services.adequacy import critical_feeders as cf, eh_stages, enough_draws as E, lole_verdict as lv, mc, mc_zonal
from services.adequacy import feeder_interruptions as fi, outage_frequency as of
from services.adequacy.interruption_draws import InterruptionDraws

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
    if os.environ.get("APP_SEED"): real = E.study_seed; monkeypatch.setattr(E, "study_seed", lambda seed: real(int(os.environ["APP_SEED"])))
    got, sims = {}, []
    own, specs = eh_stages._critical_pockets, cf.mc_pocket_specs
    zon, one = mc_zonal.simulate_zonal_blocks, mc._simulate_blocks
    def pockets(network, scope, inputs, *, cfg):
        got.update(cfg=cfg, net=network, rows=scope.critical_feeders); return own(network, scope, inputs, cfg=cfg)
    def mc_specs(n, rows, ps, inputs): got["pockets"] = ps; return specs(n, rows, ps, inputs)
    def zonal(z, **k): sims.append((z.hub, z.areas)); return zon(z, **k)
    zonal.counts_pockets = getattr(zon, "counts_pockets", False)
    def hub(x, **k): sims.append((x, ())); return one(x, **k)
    monkeypatch.setattr(eh_stages, "_critical_pockets", pockets); monkeypatch.setattr(cf, "mc_pocket_specs", mc_specs)
    monkeypatch.setattr(mc_zonal, "simulate_zonal_blocks", zonal); monkeypatch.setattr(mc, "_simulate_blocks", hub)
    t = time.time(); r = client.post("/api/results/eh_study", json=body); assert r.status_code == 200, r.text
    while (st := client.get("/api/results/eh_study").json())["status"] == "running": time.sleep(1)
    rep = st.get("report") or {}; c = (rep.get("sections") or {}).get("certification") or {}; p = c.get("payload") or {}
    res = dict(tid=tid, body=body, status=st["status"], error=st.get("error"), voll=cfg.get("voll"), settings_differ=differs, study_s=round(time.time() - t),
               cert=dict(status=c.get("status"), note=c.get("note"), n=p.get("n_samples"), goal=p.get("goal"), target=p.get("target_lole_h"),
                         by={k: [v.get("lole_hours"), v.get("lole_ci")] for k, v in (p.get("by_period") or {}).items()}, lole=[p.get("lole_hours"), p.get("lole_ci")]))
    monkeypatch.undo()
    if sims:
        x, areas = sims[0]; ps = got["pockets"]; net = got["net"]
        res["units"] = [(u.name, round(float(u.capacity_mw), 2)) for u in x.units]; res["stores"] = [(s.name, round(float(s.p_nom_mw), 2)) for s in x.storage]
        res["periods"] = [str(q[0]) for q in x.periods]
        sampled = {cf.mc_pocket_name(q): q.pocket_buses for q in ps if q.sampled}
        behind = {cf.mc_pocket_name(q): q.pocket_buses for q in ps if not q.sampled and q.unmet is None}
        marked = of.critical_names(net); sets = {"as_marked": marked}
        if "cooling" in net.loads.index: sets["with_cooling"] = marked | {"cooling"}
        for tag, names in sets.items():
            cr = of.critical_load(net, names, cfg=got["cfg"], pocket_buses=sampled, feeder_buses=behind)
            feeders, left = fi.closed_form(ps, got["rows"], cr.behind_feeders if cr else None)
            tally = of.Tally(x, areas=areas, feeders=feeders, left_out=left, critical=cr); also = InterruptionDraws(tally, 1.0)
            if not left: tally.lacks = []  # as if the switchgear were in
            class Alone:
                def __init__(s): s.counts = lv.looks(500, E.MAX_LOOP_DRAWS); s.looked = 0
                def room(s, n): return next((q for q in s.counts if q > n), n) - n
                def drew(s, n): pass
                def __call__(s, hours): s.looked = len(hours[0]); return also(s.looked, len(s.counts))
            u = Alone(); t0 = time.time(); kw = dict(draws=500, max_draws=u.counts[-1], seed=E.study_seed(int(os.environ.get("APP_SEED", 0))), until=u, batch=E._batch(x), count=tally.count)
            rr = mc_zonal.zonal_mc_adequacy(mc_zonal.ZonalInputs(hub=x, areas=tuple(areas)), **kw) if areas else mc.mc_adequacy(x, **kw)
            f = also.result(rr)
            res[tag] = dict(names=sorted(names), left=left, seconds=round(time.time() - t0, 1), draws=u.looked, goal=f["goal"], by_period=f["by_period"])
    (OUT / f"app-{tid}.json").write_text(json.dumps(res, default=str, indent=1))
