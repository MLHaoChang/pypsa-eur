# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Campus study of every solved template. Copy into pypsa-gui/backend/tests, set NINE_IN (solve9.py output) and NINE_OUT; NINE_FIELD=1 sets physical_connection on the hybrid plant."""

import json
import os
import pathlib
import shutil

import pandas as pd
import pytest
from services import campus_electrical_service as ce
from services import control_strategy as st
from services import project_registry
from tests.test_campus_electrical_service import hub, user_and_db  # noqa: F401

N = pathlib.Path(os.environ["NINE_IN"])
OUT = pathlib.Path(os.environ["NINE_OUT"])


@pytest.mark.parametrize("tid", sorted(p.stem for p in N.glob("eh_*.nc")))
def test_nine(hub, tid):  # noqa: F811
    d = project_registry.ensure_project_dir(hub)
    if (N / f"{tid}_side").is_dir():
        shutil.copytree(N / f"{tid}_side", d, dirs_exist_ok=True)
    nc = N / f"{tid}.nc"
    shutil.copy(nc, d / "network.nc")
    if os.environ.get("NINE_FIELD"):
        import pypsa

        n = pypsa.Network(str(nc))
        if {"grid_import", "grid_export"} <= set(n.links.index):
            n.links["physical_connection"] = ""
            n.links.loc[["grid_import", "grid_export"], "physical_connection"] = (
                "grid connection"
            )
            n.export_to_netcdf(str(d / "network.nc"))
    o = {"tid": tid}
    try:
        dr = ce.draft(hub)
        o["skipped"] = dr["skipped"]
        ce.run(hub, {"invest": False})
    except Exception as e:
        o["run_error"] = str(getattr(e, "detail", e))[:400]
    run = ce.campus_dir(hub) / "run"
    for k, f in dict(
        planning="campus_planning.json",
        planning_error="planning_error.json",
        strength="campus_strength.json",
        strength_error="strength_error.json",
        requirement="campus_requirement.json",
    ).items():
        if (run / f).is_file():
            o[k] = json.loads((run / f).read_text())
    if (run / "campus_planning.csv").is_file():
        t = pd.read_csv(run / "campus_planning.csv")
        o["cases"] = (
            t[["period", "hour_kind", "contingency_id", "verdict", "load_lost_mw"]]
            .astype(str)
            .values.tolist()
        )
    if (run / "campus_compliance.csv").is_file():
        t = pd.read_csv(run / "campus_compliance.csv")
        o["compliance"] = t.astype(str).to_dict("records")
    try:
        p = st.proposal(hub)
        o["cs"] = {k: p[k] for k in ("state", "reason", "missing", "escr_eff", "poc")}
        o["cs_modes"] = {r["unit"]: r["mode"] for r in p["rows"]}
    except Exception as e:
        o["cs_error"] = str(getattr(e, "detail", e))[:400]
    shutil.copytree(
        run, OUT / f"{tid}_run", dirs_exist_ok=True
    ) if run.is_dir() else None
    (OUT / f"{tid}.json").write_text(json.dumps(o, indent=1, default=str))
