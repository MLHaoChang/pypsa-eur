"""Scratch: one template's prepared campus run, kept for two code versions."""
import os, shutil, yaml
from services import campus_electrical_service as ce, project_registry
from tests.test_campus_island_cuts_e2e import user_and_db  # noqa: F401
from tests.test_eh_staged_hubs import T, _solve
TID = os.environ["TID"]

def test_one(user_and_db, reset_backend, monkeypatch, tmp_path):  # noqa: F811
    n, _c, _s = _solve(TID, monkeypatch, tmp_path)
    db, user = user_and_db
    row = project_registry.create_root(db, user, f"zz {TID}")
    d = project_registry.ensure_project_dir(row)
    n.export_to_netcdf(str(d / "network.nc")); T.write_sidecars(d, TID)
    ce.draft(row)
    spec = yaml.safe_load((ce.campus_dir(row) / ce.CAMPUS_FILE).read_text()); run = ce.campus_dir(row) / "run"
    ce.cs.prepare_campus(run, spec, ce._network(row)); ce._write_island_tables(row, run, spec, ce._network(row))
    ce.cs.rank_campus(run, k=ce.DEFAULTS["k"])
    shutil.copytree(run, os.environ["OUT"], dirs_exist_ok=True)
