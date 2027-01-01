# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Template -> solve -> draft -> campus study with purchases; copies the run and the draft to SB_OUT."""
import os, pathlib, queue, shutil, threading, json, time
from types import SimpleNamespace
from tests import template_figures as F


def test_campus(client, tmp_projects_dir, bound_ctx, monkeypatch, tmp_path):
    from services import campus_electrical_service as ce, project_registry
    from services.pypsa_service import PyPSAService
    from services.solver_service import run_simulation
    import db.session as dbs
    tid = os.environ["SB_T"]; out = pathlib.Path(os.environ["SB_OUT"]) / tid
    shutil.rmtree(out, ignore_errors=True); out.mkdir(parents=True)
    t = time.time()
    with F.open_as_project(tid, client, bound_ctx, monkeypatch, tmp_path) as (n, cfg):
        st = run_simulation(cfg, n, PyPSAService.get_lock(), threading.Event(), queue.SimpleQueue())
        assert st[0] in ("ok", "optimal"), st
        r = client.post(f"/api/projects/{tid}")
        assert r.status_code < 300, r.text[:500]
    print("solved", time.time() - t, flush=True)
    r = client.post(f"/api/campus-electrical/{tid}/draft", json={"overwrite": True})
    assert r.status_code < 300, r.text[:800]
    (out / "draft.json").write_text(r.text)
    from db.models import Project
    with dbs.SessionLocal() as db:
        p = db.query(Project).filter(Project.name == tid).one()
        from routers.campus_electrical import RunSettings
        ce.run(p, RunSettings().model_dump(), progress=lambda *a: print(a, round(time.time() - t), flush=True))
        shutil.copytree(ce.campus_dir(p), out / "campus")
    r = client.get(f"/api/campus-electrical/{tid}")
    (out / "state.json").write_text(r.text)
