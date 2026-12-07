import os, sys, time, pathlib, json
import pytest
BACKEND = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "project_templates"))
import eh_templates as T
from tests._year_base import build_for_solve
from tests.test_project_flow import _wait_idle
OUT = pathlib.Path("/tmp/claude-0/s/070139189375/scratchpad/s8/results.jsonl")

def mem(n):
    t = 0; comps = 0
    for c in n.iterate_components():
        comps += len(c.static)
        t += int(c.static.memory_usage(deep=True).sum())
        for df in c.dynamic.values():
            t += int(df.memory_usage(deep=True).sum())
    return t, comps

IDS = sorted(T.BUILDERS)
@pytest.mark.parametrize("tid", IDS)
def test_m(client, tmp_path, monkeypatch, session_ctx, tid):
    from routers import projects as P
    from services import solve_snapshot as S
    src = tmp_path / tid; src.mkdir()
    build_for_solve(T, tid).export_to_netcdf(str(src / "network.nc"))
    T.write_sidecars(src, tid)
    monkeypatch.setattr(P, "_PROJECT_TEMPLATES_DIR", tmp_path)
    r = client.post(f"/api/projects/from_template/{tid}", params={"name": f"m_{tid}"})
    assert r.status_code == 200, r.text
    name = r.json().get("name", f"m_{tid}")
    t0 = time.time()
    assert client.post("/api/simulation/run").status_code == 200
    st = _wait_idle(client, 280)
    solve_s = time.time() - t0
    ctx = session_ctx(client)
    snap = S.held(ctx)
    from services.pypsa_service import PyPSAService
    live = PyPSAService.get_network()
    cm, ncomp = mem(snap) if snap is not None else (None, 0)
    lm, _ = mem(live)
    t1 = time.perf_counter(); S._copy(live); ms = (time.perf_counter() - t1) * 1000
    assert client.post(f"/api/projects/{name}", params={"force": True}).status_code == 200
    sd = pathlib.Path(ctx.storage_dir)
    sz = lambda f: (sd / f).stat().st_size / 1e6 if (sd / f).exists() else None
    rec = dict(tid=tid, status=st.get("status"), comps=ncomp, snaps=len(live.snapshots),
               copy_mb=cm and cm/1e6, live_mb=lm/1e6, copy_ms=ms, snap_nc=sz("solve_snapshot.nc"),
               net_nc=sz("network.nc"), solve_s=solve_s)
    with open(OUT, "a") as f: f.write(json.dumps(rec) + "\n")
