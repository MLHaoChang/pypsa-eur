# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""Solve one shipped template and run the campus study's first steps (prepare,
island tables, rank with the app's default k); keep the run directory."""
import os
import shutil
from pathlib import Path

import pytest
import yaml

from services import campus_electrical_service as ce
from services import project_registry
from tests.test_campus_electrical_service import user_and_db  # noqa: F401
from tests.test_eh_staged_hubs import T, _solve

HERE = Path(__file__).resolve().parent


@pytest.mark.parametrize("tid", os.environ["TIDS"].split(","))
def test_build(tid, user_and_db, reset_backend, monkeypatch, tmp_path):  # noqa: F811
    n, _cfg, _state = _solve(tid, monkeypatch, tmp_path)
    db, user = user_and_db
    row = project_registry.create_root(db, user, "e9 " + tid)
    d = project_registry.ensure_project_dir(row)
    n.export_to_netcdf(str(d / "network.nc"))
    T.write_sidecars(d, tid)
    ce.draft(row)
    spec = yaml.safe_load((ce.campus_dir(row) / ce.CAMPUS_FILE).read_text())
    out = HERE / "runs" / tid
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    shutil.copy(d / "network.nc", out / "network.nc")
    run = out / "chosen"
    ce.cs.prepare_campus(run, spec, out / "network.nc")
    ce._write_island_tables(row, run, spec, out / "network.nc")
    sel = ce.cs.rank_campus(run, k=ce.DEFAULTS["k"])
    hourly, _ = ce.cs.campus_tables(run)
    print("BUILT", tid, len(sel), "of", len(hourly.groupby(["period", "hour"])), "hours",
          "island tables", ce.cs._island_tables(run) is not None)
