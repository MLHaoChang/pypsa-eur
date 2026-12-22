import json, os, time, pickle, dataclasses, pypsa, pytest
from tests.test_adequacy_mc_endpoint import _poll
S = "/tmp/claude-0/s/444156757879/scratchpad/e7/"; OUT = os.environ["NINE_OUT"]
T = os.environ["NINE_T"].split(",")
def _say(**k):
    with open(OUT, "a") as f: f.write(json.dumps(k, default=str) + "\n")
@pytest.mark.parametrize("what", ["mc", "coupling_loop", "margin_loop"])
@pytest.mark.parametrize("tid", T)
def test_run(client, install_network, session_ctx, tmp_path, tid, what):
    n = pypsa.Network(S + tid + ".nc"); install_network(n)
    ctx = session_ctx(client); ctx.storage_dir = str(tmp_path)
    try:
        from project_templates import eh_templates as E
        from services.adequacy.island_config import SIDECAR_NAME
        if tid in E.ISLAND_CONFIG: (tmp_path / SIDECAR_NAME).write_text(json.dumps(E.ISLAND_CONFIG[tid]))
    except Exception as exc: _say(tid=tid, note=str(exc))
    cfg = pickle.load(open(S + tid + ".cfg", "rb"))
    goal = 1.0
    ctx.solver_state["solver_config"] = dataclasses.replace(cfg, target_lole_h=goal)
    body = {"seed": 1} if what == "mc" else {"draws": 2000, "max_solves": 4, "seed": 1}
    t = time.time(); r = client.post("/api/results/" + what, json=body)
    if r.status_code != 200: return _say(tid=tid, what=what, code=r.status_code, text=r.json().get("detail"), s=time.time() - t)
    b = {}
    while time.time() - t < 200:
        x = client.get("/api/results/" + what)
        if x.status_code == 200 and x.json().get("status") != "running": b = x.json(); break
        time.sleep(.1)
    s = round(time.time() - t, 1)
    if what == "mc":
        m = (b.get("result") or {}).get("metrics") or {}; y = m.get("horizon_years") or 1
        _say(tid=tid, what=what, s=s, status=b.get("status"), err=b.get("error"), lole=m.get("lole_hours", 0) / y, ci=[v / y for v in m.get("lole_ci", [])], n=m.get("n_samples"), goal=(b.get("result") or {}).get("goal"))
    else:
        y = b.get("horizon_years") or 1
        its = [(i.get("mc") or {}) for i in b.get("iterations") or []]
        _say(tid=tid, what=what, s=s, status=b.get("status"), err=b.get("error"), solves=b.get("solves_used"), confident=b.get("confident"), verdict=(b.get("verdict") or "")[:700],
             its=[(round(i["lole_hours"] / y, 3), [round(v / y, 3) for v in i["lole_ci"]], i["goal"]["verdict"]) for i in its if i])
