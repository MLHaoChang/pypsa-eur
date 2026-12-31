# ruff: noqa
import json, os, pathlib, time
import pytest
from tests.test_energy_hub_templates_e2e import T, _poll

@pytest.mark.parametrize("tid", os.environ["M_TIDS"].split(","))
def test_measure(tid, client, tmp_path, monkeypatch, tmp_projects_dir):
    from routers import projects as P
    from services.pypsa_service import PyPSAService
    from services.adequacy.metrics import horizon_years; from tests.test_energy_hub_templates_e2e import T as _T
    src = tmp_path / tid; src.mkdir()
    if tid != "eh_site":
        T.BUILDERS[tid]().export_to_netcdf(str(src / "network.nc")); T.write_sidecars(src, tid)
        monkeypatch.setattr(P, "_PROJECT_TEMPLATES_DIR", tmp_path)
    r = client.post(f"/api/projects/from_template/{tid}", params={"name": f"t_{tid}"}, **({"json": __import__("project_templates.eh_site",fromlist=["x"]).form_schema()["presets"]["hospital"]} if tid=="eh_site" else {})); assert r.status_code == 200, r.text
    out = pathlib.Path(os.environ["M_OUT"].format(tid=tid)); got = {}
    years = 1.0 if tid == 'eh_site' else float(horizon_years(_T.BUILDERS[tid]()))
    def go(what, body):
        t = time.time(); r = client.post(f"/api/results/{what}", json=body)
        st = r.json() if r.status_code != 200 else _poll(client, f"/api/results/{what}", timeout=6000)
        got[what] = {"code": r.status_code, "s": round(time.time() - t), "st": st}
        out.write_text(json.dumps(got, default=str))
    for w in ("coupling_loop", "margin_loop"):
        go(w, {"target_lole_h": 3.0 * years})
    r = client.post("/api/simulation/run", json={}); got["solve"] = [r.status_code, r.text[:300]]
    t0 = time.time()
    while time.time() - t0 < 900:
        s = client.get("/api/simulation/status").json(); got["status"] = s
        if s.get("status") not in ("running", "queued", "starting"): break
        time.sleep(.3)
    go("mc", {})
