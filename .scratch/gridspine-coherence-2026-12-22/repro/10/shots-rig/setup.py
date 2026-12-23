# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
import json, os, sys, uuid, shutil, warnings

warnings.filterwarnings("ignore")
R = "/home/user/pypsa-eur"
sys.path[:0] = [R + "/pypsa-gui/backend", R]
os.chdir(sys.path[0])
from fastapi.testclient import TestClient
from main import app
import threading, queue

with TestClient(app) as c:
    from db.models import Project, User
    from db.session import SessionLocal
    from services import gridspine_service as gs, project_registry as pr
    from project_templates._build import build_ieee39
    from services.solver_service import SolverConfig, run_simulation

    db = SessionLocal()
    user = db.query(User).filter_by(email="admin@example.com").one()

    def base():
        n = build_ieee39()
        n.set_snapshots(n.snapshots[16:19])
        n.generators["committable"] = False
        n.generators["p_min_pu"] = 0.0
        n.loads["carrier"] = "AC"
        return n

    def project(name, n, **k):
        assert (
            run_simulation(
                SolverConfig(**k),
                n,
                threading.Lock(),
                threading.Event(),
                queue.SimpleQueue(),
            )[0]
            == "ok"
        )
        row = pr.create_root(db, user, name)
        n.export_to_netcdf(str(pr.ensure_project_dir(row) / "network.nc"))
        (pr.project_dir(row) / "metadata.json").write_text(
            json.dumps(
                {
                    "objective": float(n.objective),
                    "condition": "optimal",
                    "status": "ok",
                }
            )
        )
        return row

    def study(name, src):
        s = gs.create_study(
            db,
            user,
            name,
            config={"hours": 24, "k": 1, "window": 24, "overlap": 0, "screen": False},
        )
        row = db.get(Project, uuid.UUID(s["id"]))
        gs.set_dispatch_source(db, row, {"from_project": src}, user=user)
        try:
            gs.run_pipeline(db, row, queued=False)
        except Exception as e:
            print(name, str(getattr(e, "detail", e))[:200])
        return row

    n = base()
    n.set_investment_periods([2030, 2040])
    n.add(
        "StorageUnit",
        "Battery North",
        bus="BUS_16",
        p_nom=50,
        p_min_pu=0.0,
        p_max_pu=0.0,
    )
    n.add("Bus", "H2 site")
    n.add("Link", "Fuel cell", bus0="H2 site", bus1="BUS_20", p_nom=60, active=False)
    n.loads.loc["LD_BUS_20", "carrier"] = "industry"
    project(
        "Quiet site",
        n,
        multi_investment_periods=True,
        load_scalers_by_carrier={
            "electrical": {"2040": 1.1},
            "industry": {"2040": 1.05},
        },
    )
    study("Study quiet site", "Quiet site")
    n = base()
    n.add(
        "StorageUnit",
        "Battery North",
        bus="BUS_16",
        p_nom=800,
        max_hours=4,
        state_of_charge_initial=3200,
    )
    project("Battery site", n)
    study("Study battery site", "Battery site")
    old = gs.create_study(
        db,
        user,
        "Study old run",
        config={"hours": 24, "k": 1, "window": 24, "overlap": 0, "screen": False},
    )
    orow = db.get(Project, uuid.UUID(old["id"]))
    run = pr.project_dir(orow) / "gridspine" / "run"
    shutil.copytree(
        R + "/tests/gridspine/fixtures/run_before_balance_record",
        run,
        dirs_exist_ok=True,
    )
    s = gs.create_study(
        db,
        user,
        "Study reused run",
        config={"hours": 24, "k": 1, "window": 24, "overlap": 0, "screen": False},
    )
    row = db.get(Project, uuid.UUID(s["id"]))
    for cand in (str(run), "Study old run"):
        try:
            gs.set_dispatch_source(db, row, {"from_dispatch": cand}, user=user)
            break
        except Exception as e:
            print("SRC", cand, getattr(e, "detail", e))
    gs.run_pipeline(db, row, queued=False)
    print("NOTES", gs.get_stage_status(row)["source_unchecked"])
    # a reuse whose project was solved and saved again
    n = base()
    row = project("Edited site", n)
    first = study("Study edited site", "Edited site")
    s = gs.create_study(
        db,
        user,
        "Study of an old dispatch",
        config={"hours": 24, "k": 1, "window": 24, "overlap": 0, "screen": False},
    )
    second = db.get(Project, uuid.UUID(s["id"]))
    gs.set_dispatch_source(
        db, second, {"from_dispatch": str(gs.run_dir(first))}, user=user
    )
    gs.run_pipeline(db, second, queued=False)
    n.add(
        "StorageUnit",
        "Battery North",
        bus="BUS_16",
        p_nom=800,
        max_hours=4,
        state_of_charge_initial=3200,
    )
    assert n.optimize(solver_name="highs") == ("ok", "optimal")
    n.export_to_netcdf(str(pr.project_dir(row) / "network.nc"))
    print("NOTES", gs.get_stage_status(second)["source_unchecked"])
