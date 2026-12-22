# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
A study that reads a project's SAVED solve refuses one that no longer matches the
project's inputs (GridSpine coherence issue 01): the campus study (draft, queue,
run) and the planning study (source, run), through the routes, the solve queue
and the real solver.
"""

import time
import uuid

import pandas as pd
import pypsa
import pytest
from fastapi import HTTPException

from db.models import Project
from services import campus_electrical_service as ce
from services import gridspine_service as gs
from services import project_registry, saved_solve
from services.provenance_graph import runs
from tests.test_campus_electrical_service import hub_network
from tests.test_gridspine_network_source import (  # noqa: F401 — fixtures
    CONFIG,
    _solved_template_nc,
    solved,
    study,
    user_and_db,
)

KIND = "saved_solve_out_of_date"
RUN = {"k": 1, "invest": False}


def _ok(response):
    assert response.status_code < 300, response.text
    return response.json()


def solve(client, **config):
    if config:
        _ok(client.put("/api/simulation/solver_config", json=config))
    _ok(client.post("/api/simulation/run", json={}))
    for _ in range(1200):
        s = client.get("/api/simulation/status").json()
        if s["status"] not in ("running", "solving", "queued"):
            return s
        time.sleep(0.05)
    raise AssertionError(s)


def save(client, name="Hub"):
    _ok(client.post(f"/api/projects/{name}"))


def set_load(client, mw):
    _ok(client.put("/api/network/loads/dc_load", json={"name": "dc_load", "bus": "mv", "p_set": mw}))


def wait_job(client, job_id):
    for _ in range(1200):
        jobs = client.get("/api/simulation/queue").json()["jobs"]
        job = next(j for j in jobs if j["id"] == job_id)
        if job["status"] not in ("queued", "running"):
            return job
        time.sleep(0.05)
    raise AssertionError(job)


@pytest.fixture
def row(_auth_db, tmp_projects_dir):
    """The project row by name, detached."""

    def get(name="Hub"):
        with _auth_db[1]() as db:
            found = db.query(Project).filter(Project.name == name).one()
            db.expunge(found)
            return found

    return get


@pytest.fixture
def hub(client, install_network, tmp_projects_dir, row):
    """A priced campus hub solved and saved through the routes, with a drafted campus file."""
    install_network(hub_network(solved=False, priced=True))
    save(client)
    assert solve(client)["condition"] == "optimal"
    save(client)
    ce.draft(row())
    return row()


def refused(call):
    with pytest.raises(HTTPException) as err:
        call()
    assert err.value.status_code == 409, err.value.detail
    assert err.value.detail["error_kind"] == KIND
    return err.value.detail["message"]


def test_a_campus_run_is_refused_on_a_dispatch_the_edit_left_behind(client, hub):
    set_load(client, 55.0)
    save(client)
    assert "changed after the solve" in refused(lambda: ce.enqueue_run(hub, RUN))
    assert "changed after the solve" in refused(lambda: ce.run(hub, RUN))
    response = client.post("/api/campus-electrical/Hub/run", json=RUN)
    assert response.status_code == 409 and response.json()["detail"]["error_kind"] == KIND


def test_a_campus_run_is_refused_after_a_failed_solve(client, hub):
    set_load(client, 95.0)  # above import + PV + battery
    assert solve(client)["condition"] != "optimal"
    save(client)
    refused(lambda: ce.run(hub, RUN))


def test_a_current_solve_and_an_undone_edit_are_accepted(client, hub):
    assert ce.run(hub, RUN)["results"]
    set_load(client, 95.0)
    solve(client)  # infeasible over the full horizon: nothing written
    set_load(client, 40.0)
    save(client)
    assert ce.run(hub, RUN)["results"]


def set_series(client, values):
    index = pd.date_range("2030-07-01", periods=len(values), freq="h")
    _ok(
        client.put(
            "/api/network/timeseries/loads/p_set",
            json={"index": [str(t) for t in index], "columns": ["dc_load"], "data": [[v] for v in values]},
        )
    )


def set_pv(client, mw):
    _ok(client.put("/api/network/generators/pv", json={"name": "pv", "bus": "mv", "carrier": "solar", "p_nom": mw}))


def saved_supply(row):
    n = pypsa.Network(str(project_registry.project_dir(row) / "network.nc"))
    return n.generators_t.p["grid_supply"].to_numpy()


ROLLING = {"solve_strategy": "rolling", "rolling_horizon": 6, "rolling_overlap": 0}


def test_a_failed_rolling_solve_never_reads_current_once_the_edit_is_undone(client, hub):
    set_series(client, [40.0] * 6 + [75.0] * 6)
    assert solve(client, **ROLLING)["condition"] == "optimal"
    save(client)
    assert ce.run(hub, RUN)["results"]
    before = saved_supply(hub)

    set_pv(client, 3.0)  # the import alone carries window 1, not window 2
    assert solve(client)["condition"] != "optimal"
    set_pv(client, 20.0)
    save(client)
    after = saved_supply(hub)
    assert (after[:6] != before[:6]).any(), "window 1 must have been written"
    assert "part of the dispatch" in refused(lambda: ce.run(hub, RUN))
    # A full solve then clears the mark.
    assert solve(client)["condition"] == "optimal"
    save(client)
    assert ce.run(hub, RUN)["results"]


# ── no false refusals: solved and saved through the routes, the project reads current ──


def judged(row, name="Hub"):
    return runs.saved_run_state(project_registry.project_dir(row(name)), name)


def _multi_period():
    n = hub_network(solved=False, priced=True)
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2035], n.snapshots]))
    n.investment_periods = [2030, 2035]
    return n


@pytest.mark.parametrize(
    "build", [lambda: hub_network(solved=False, priced=True), _multi_period], ids=["single", "multi"]
)
def test_a_solved_and_saved_project_reads_current(client, install_network, tmp_projects_dir, row, build):
    install_network(build())
    save(client)
    assert solve(client, multi_investment_periods=build is _multi_period)["condition"] == "optimal"
    save(client)
    assert judged(row).state == "current"


def test_uploaded_series_at_their_default_or_longer_than_the_snapshots_read_current(client, hub, row):
    index = [str(t) for t in pd.date_range("2030-07-01", periods=12, freq="h")]
    _ok(
        client.put(
            "/api/network/timeseries/generators/p_max_pu",
            json={"index": index, "columns": ["pv"], "data": [[1.0]] * 12},
        )
    )
    set_series(client, [40.0] * 12)
    solve(client)
    save(client)
    assert judged(row).state == "current"
    _ok(client.post("/api/network/snapshots", json={"start": "2030-07-01", "end": "2030-07-01 05:00", "freq": "h"}))
    assert solve(client)["condition"] == "optimal"
    save(client)
    assert judged(row).state == "current"


def test_an_idle_unit_and_a_finance_edit_read_current(client, install_network, tmp_projects_dir, row):
    n = hub_network(solved=False, priced=True)
    n.add("Generator", "standby", bus="mv", p_nom=5.0, marginal_cost=900.0)  # never runs: no column in the file
    install_network(n)
    save(client)
    assert solve(client)["condition"] == "optimal"
    save(client)
    assert judged(row).state == "current"


def test_a_project_solved_by_the_queue_reads_current(client, hub, row):
    job = _ok(client.post("/api/simulation/queue", json={"project_id": "Hub"}))
    assert wait_job(client, job.get("id") or job["job"]["id"])["status"] == "completed"
    assert judged(row).state == "current"


# ── the planning study ──


@pytest.fixture
def grid(client, install_network, tmp_projects_dir, tmp_path_factory, row):
    """The solved IEEE 39-bus template, saved with the record of its solve, and a study that reads it."""
    install_network(pypsa.Network(str(_solved_template_nc(tmp_path_factory))))
    save(client, "Grid")
    assert solve(client)["condition"] == "optimal"
    save(client, "Grid")
    return row("Grid")


def derate(client):
    names = client.get("/api/network/generators").json()
    names = [g["name"] for g in names]
    _ok(
        client.patch(
            "/api/network/_bulk",
            json={"component_class": "Generator", "names": names, "updates": {"p_nom": 100.0}},
        )
    )


def test_a_planning_study_is_refused_at_the_source_the_start_and_the_worker(client, grid, study, user_and_db):
    db, user = user_and_db
    source = {"from_project": "Grid"}
    gs.set_dispatch_source(db, study, source, user=user)
    assert gs.run_pipeline(db, study, user, queued=False)["status"] == "completed"
    run_dir = gs.run_dir(study)
    assert saved_solve.read_check(run_dir)["state"] == "current"
    finished = {p.name: p.read_bytes() for p in run_dir.glob("*.csv")}

    derate(client)
    save(client, "Grid")
    refused(lambda: gs.set_dispatch_source(db, study, source, user=user))
    refused(lambda: gs.run_pipeline(db, study, user))
    refused(lambda: gs.run_pipeline(db, study, user, queued=False))
    refused(lambda: gs.run_study_dir(gs.gridspine_dir(study)))
    assert {p.name: p.read_bytes() for p in run_dir.glob("*.csv")} == finished, "the refusal left the study alone"

    # Another study taking this one's dispatch is refused for the same network; so is resuming this one.
    other = db.get(Project, uuid.UUID(gs.create_study(db, user, "Second", config=CONFIG)["id"]))
    taken = {"from_dispatch": str(run_dir)}
    assert "behind the chosen study" in refused(lambda: gs.set_dispatch_source(db, other, taken, user=user))
    assert "behind the chosen study" in refused(lambda: gs.update_config(other, taken, db=db, user=user))
    assert "behind the chosen study" in refused(lambda: gs.set_dispatch_source(db, study, taken, user=user))


def test_an_unverified_source_is_accepted_and_the_mark_travels(user_and_db, study, solved):
    db, user = user_and_db
    gs.set_dispatch_source(db, study, {"from_project": solved.name}, user=user)
    assert gs.run_pipeline(db, study, user, queued=False)["status"] == "completed"
    check = saved_solve.read_check(gs.run_dir(study))
    assert check["state"] == "unknown" and check["reason"] == runs.UNRECORDED

    other = db.get(Project, uuid.UUID(gs.create_study(db, user, "Second", config=CONFIG)["id"]))
    gs.set_dispatch_source(db, other, {"from_dispatch": str(gs.run_dir(study))}, user=user)
    assert gs.run_pipeline(db, other, user, queued=False)["status"] == "completed"
    assert saved_solve.read_check(gs.run_dir(other)) == check

    (gs.run_dir(study) / saved_solve.CHECK_FILE).unlink()  # a study from before the check
    found, _ = gs.check_dispatch_source(gs.read_config(other), gs.gridspine_dir(other))
    assert (found.state, found.reason) == ("unknown", saved_solve.UNCHECKED)


def test_a_network_saved_between_the_check_and_the_load_is_refused(user_and_db, study, solved, monkeypatch):
    db, user = user_and_db
    gs.set_dispatch_source(db, study, {"from_project": solved.name}, user=user)
    nc = project_registry.project_dir(solved) / "network.nc"
    real = gs.run_study

    def swap(*args, **kw):
        n = pypsa.Network(str(nc))
        n.generators["p_nom"] += 1.0
        n.export_to_netcdf(str(nc))
        return real(*args, **kw)

    monkeypatch.setattr(gs, "run_study", swap)
    with pytest.raises(HTTPException) as err:
        gs.run_pipeline(db, study, user, queued=False)
    assert err.value.detail["error_kind"] == "saved_solve_moved" and "Try again" in err.value.detail["message"]
    assert not (gs.run_dir(study) / "dispatch.csv").exists()
