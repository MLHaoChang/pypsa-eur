# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
# ruff: noqa: F811 - pytest fixtures imported by name
"""
A study that reads a project's SAVED solve refuses one that no longer matches the
project's inputs (GridSpine coherence issue 01): the campus study (draft, queue,
run) and the planning study (source, run), through the routes, the solve queue
and the real solver.
"""

import json
import shutil
import time
import uuid
from dataclasses import replace
from datetime import datetime, UTC

import pandas as pd
import pypsa
import pytest
from fastapi import HTTPException

from db.models import Organization, Project
from services import campus_electrical_service as ce
from services import campus_island_cuts as cic
from services import gridspine_service as gs
from services import project_registry, saved_solve, solve_queue
from services.provenance_graph import runs
from services.validation_service import AC_PF_NO_STAGES
from tests.test_ac_pf_no_stages import _save_with_a_flow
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
    _ok(
        client.put(
            "/api/network/loads/dc_load",
            json={"name": "dc_load", "bus": "mv", "p_set": mw},
        )
    )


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


@pytest.fixture
def paused_queue():
    solve_queue.solve_queue.pause()
    yield solve_queue.solve_queue
    solve_queue.solve_queue.resume()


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
    assert (
        response.status_code == 409 and response.json()["detail"]["error_kind"] == KIND
    )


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


def test_a_draft_and_a_ratings_refresh_are_refused(client, hub):
    campus = ce.campus_dir(hub) / ce.CAMPUS_FILE
    before = campus.read_bytes()
    set_load(client, 55.0)
    save(client)
    refused(lambda: ce.draft(hub, overwrite=True))
    refused(lambda: cic.refresh_ratings(hub))
    assert campus.read_bytes() == before


def test_a_queued_campus_run_judges_the_solve_again_and_says_why_in_words(
    client, hub, paused_queue
):
    job = ce.enqueue_run(hub, RUN)
    set_load(client, 55.0)
    save(client)
    paused_queue.resume()
    done = wait_job(client, job.get("id") or job["job_id"])
    assert done["status"] == "failed"
    assert done["error"].startswith(
        "The saved results of project 'Hub' are out of date: "
    ), done["error"]


def shift(nc):
    """Another save of the project, landing now."""
    n = pypsa.Network(str(nc))
    n.generators["p_nom"] += 1.0
    n.export_to_netcdf(str(nc))


def moved(call):
    with pytest.raises(HTTPException) as err:
        call()
    assert (
        err.value.status_code == 409
        and err.value.detail["error_kind"] == "saved_solve_moved"
    )
    assert "Try again" in err.value.detail["message"]


@pytest.mark.parametrize("when", ["before", "after", "read only"])
def test_a_save_between_the_campus_check_and_its_load_is_refused(
    hub, monkeypatch, when
):
    real = ce.cs.prepare_campus

    def prepare(work, spec, nc, *args, **kw):
        judged_bytes = nc.read_bytes()
        if when != "after":
            shift(nc)
        out = real(work, spec, nc, *args, **kw)
        if when == "read only":  # the judged file is back, but the study read another
            nc.write_bytes(judged_bytes)
        if when == "after":
            shift(nc)
        return out

    monkeypatch.setattr(ce.cs, "prepare_campus", prepare)
    moved(lambda: ce.run(hub, RUN))
    assert not (ce.campus_dir(hub) / "run" / ce.cs.CAMPUS_MANIFEST).exists()


@pytest.mark.parametrize(
    "call",
    [lambda p: ce.draft(p, overwrite=True), cic.refresh_ratings],
    ids=["draft", "refresh"],
)
def test_a_save_between_the_check_and_the_draft_is_refused(hub, monkeypatch, call):
    real = ce.cs.draft_from_project

    def draft(nc, **kw):
        shift(nc)
        return real(nc, **kw)

    monkeypatch.setattr(ce.cs, "draft_from_project", draft)
    moved(lambda: call(hub))


def set_series(client, values):
    index = pd.date_range("2030-07-01", periods=len(values), freq="h")
    _ok(
        client.put(
            "/api/network/timeseries/loads/p_set",
            json={
                "index": [str(t) for t in index],
                "columns": ["dc_load"],
                "data": [[v] for v in values],
            },
        )
    )


def set_pv(client, mw):
    _ok(
        client.put(
            "/api/network/generators/pv",
            json={"name": "pv", "bus": "mv", "carrier": "solar", "p_nom": mw},
        )
    )


def saved_supply(row):
    n = pypsa.Network(str(project_registry.project_dir(row) / "network.nc"))
    return n.generators_t.p["grid_supply"].to_numpy()


ROLLING = {"solve_strategy": "rolling", "rolling_horizon": 6, "rolling_overlap": 0}


def test_a_failed_rolling_solve_leaves_the_run_before_it_whole(client, hub):
    """Refused while the edit stands. Once it is undone the project reads current, and its dispatch is the earlier
    run's in every hour, also in those that the failed run had written (E1-62 changes C1 of coherence 01)."""
    set_series(client, [40.0] * 6 + [75.0] * 6)
    set_pv(client, 20.0)
    assert solve(client, **ROLLING)["condition"] == "optimal"
    save(client)
    assert ce.run(hub, RUN)["results"]
    before = saved_supply(hub)

    set_pv(client, 3.0)  # the import alone carries window 1, not window 2
    assert solve(client)["condition"] != "optimal"
    save(client)
    assert runs.CHANGED in refused(lambda: ce.run(hub, RUN))
    set_pv(client, 20.0)
    save(client)
    assert (saved_supply(hub) == before).all()
    assert ce.run(hub, RUN)["results"]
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
    "build",
    [lambda: hub_network(solved=False, priced=True), _multi_period],
    ids=["single", "multi"],
)
def test_a_solved_and_saved_project_reads_current(
    client, install_network, tmp_projects_dir, row, build
):
    install_network(build())
    save(client)
    assert (
        solve(client, multi_investment_periods=build is _multi_period)["condition"]
        == "optimal"
    )
    save(client)
    assert judged(row).state == "current"


def test_uploaded_series_at_their_default_or_longer_than_the_snapshots_read_current(
    client, hub, row
):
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
    _ok(
        client.post(
            "/api/network/snapshots",
            json={"start": "2030-07-01", "end": "2030-07-01 05:00", "freq": "h"},
        )
    )
    assert solve(client)["condition"] == "optimal"
    save(client)
    assert judged(row).state == "current"


def test_an_idle_unit_reads_current(client, install_network, tmp_projects_dir, row):
    n = hub_network(solved=False, priced=True)
    n.add(
        "Generator", "standby", bus="mv", p_nom=5.0, marginal_cost=900.0
    )  # never runs: no column in the file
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
            json={
                "component_class": "Generator",
                "names": names,
                "updates": {"p_nom": 100.0},
            },
        )
    )


def test_a_planning_study_is_refused_at_the_source_the_start_and_the_worker(
    client, grid, study, user_and_db
):
    db, user = user_and_db
    source = {"from_project": "Grid"}
    gs.set_dispatch_source(db, study, source, user=user)
    assert gs.run_pipeline(db, study, user, queued=False)["status"] == "completed"
    run_dir = gs.run_dir(study)
    assert saved_solve.read_check(run_dir)["state"] == "current"
    finished = {p.name: p.read_bytes() for p in run_dir.glob("*.csv")}

    # A file saved again without an input edit is still the same solve.
    nc = project_registry.project_dir(grid) / "network.nc"
    n = pypsa.Network(str(nc))
    n.meta["note"] = "saved again"
    n.export_to_netcdf(str(nc))
    # Resuming a study whose project is gone goes on, not verified.
    away = nc.rename(nc.with_suffix(".away"))
    resumed = replace(
        gs.read_config(study), from_network=None, from_dispatch=str(run_dir)
    )
    found, _ = gs.check_dispatch_source(resumed)
    assert (found.state, found.reason) == ("unknown", saved_solve.GONE)
    away.rename(nc)
    assert gs.check_dispatch_source(resumed)[0].state == "current"

    derate(client)
    save(client, "Grid")
    refused(lambda: gs.set_dispatch_source(db, study, source, user=user))
    refused(lambda: gs.run_pipeline(db, study, user))
    refused(lambda: gs.run_pipeline(db, study, user, queued=False))
    refused(lambda: gs.run_study_dir(gs.gridspine_dir(study)))
    assert {p.name: p.read_bytes() for p in run_dir.glob("*.csv")} == finished, (
        "the refusal left the study alone"
    )

    # Another study taking this one's dispatch is refused for the same network; so is resuming this one.
    other = db.get(
        Project, uuid.UUID(gs.create_study(db, user, "Second", config=CONFIG)["id"])
    )
    taken = {"from_dispatch": str(run_dir)}
    assert "behind the chosen study" in refused(
        lambda: gs.set_dispatch_source(db, other, taken, user=user)
    )
    assert "behind the chosen study" in refused(
        lambda: gs.update_config(other, taken, db=db, user=user)
    )
    from harness import edit_card

    card = {"project_id": other.name, **taken}
    refused(lambda: edit_card.preview("gridspine_update_config", card))
    assert "behind the chosen study" in refused(
        lambda: gs.set_dispatch_source(db, study, taken, user=user)
    )


def test_a_taken_dispatch_answers_for_its_network_whatever_the_source_study_is_set_to(
    client, grid, study, user_and_db
):
    db, user = user_and_db
    gs.set_dispatch_source(db, study, {"from_project": "Grid"}, user=user)
    assert gs.run_pipeline(db, study, user, queued=False)["status"] == "completed"
    run_dir, folder = gs.run_dir(study), gs.gridspine_dir(study)
    other = db.get(
        Project, uuid.UUID(gs.create_study(db, user, "Second", config=CONFIG)["id"])
    )
    taken = replace(gs.read_config(other), from_dispatch=str(run_dir))

    def found():
        return gs.check_dispatch_source(taken)[0]

    stored = (folder / "config.json").read_text()
    own = {"from_network": None, "from_dispatch": str(run_dir)}
    own = json.dumps({**json.loads(stored), **own})
    unreadable = json.dumps({**json.loads(stored), "k": -1})
    check = run_dir / saved_solve.CHECK_FILE
    record = check.read_text()
    for config in (stored, own, unreadable):
        (folder / "config.json").write_text(config)
        assert found().state == "current"

    derate(client)
    save(client, "Grid")
    for config in (stored, own, unreadable):
        (folder / "config.json").write_text(config)
        assert "behind the chosen study" in refused(found)

    # A run from before the check has only its study's settings to go by.
    check.unlink()
    for config in (own, unreadable):
        (folder / "config.json").write_text(config)
        assert (found().state, found().reason) == ("unknown", saved_solve.UNCHECKED)
    (folder / "config.json").write_text(stored)
    assert "behind the chosen study" in refused(found)
    check.write_text(record)


def test_an_unverified_source_is_accepted_and_the_mark_travels(
    user_and_db, study, solved, monkeypatch
):
    db, user = user_and_db
    gs.set_dispatch_source(db, study, {"from_project": solved.name}, user=user)
    assert gs.run_pipeline(db, study, user, queued=False)["status"] == "completed"
    check = saved_solve.read_check(gs.run_dir(study))
    assert check["state"] == "unknown" and check["reason"] == runs.UNRECORDED
    nc = project_registry.project_dir(solved) / "network.nc"
    assert (check["network"], check["network_sha256"]) == (
        str(nc),
        runs.file_sha256(nc),
    )

    other = db.get(
        Project, uuid.UUID(gs.create_study(db, user, "Second", config=CONFIG)["id"])
    )
    gs.set_dispatch_source(
        db, other, {"from_dispatch": str(gs.run_dir(study))}, user=user
    )
    assert gs.run_pipeline(db, other, user, queued=False)["status"] == "completed"
    assert saved_solve.read_check(gs.run_dir(other)) == check

    # A third study taking the second one's dispatch answers for the project behind both.
    third = replace(gs.read_config(other), from_dispatch=str(gs.run_dir(other)))
    assert gs.check_dispatch_source(third)[0].state == "unknown"
    saved = nc.read_bytes()
    shift(nc)
    assert "behind the chosen study" in refused(lambda: gs.check_dispatch_source(third))
    nc.write_bytes(saved)

    (
        gs.run_dir(study) / saved_solve.CHECK_FILE
    ).unlink()  # a study from before the check
    found, _ = gs.check_dispatch_source(gs.read_config(other))
    assert (found.state, found.reason) == ("unknown", saved_solve.UNCHECKED)
    # That study took a finished study's dispatch; a network chosen for it since is not one its run read.
    (gs.run_dir(other) / saved_solve.CHECK_FILE).unlink()
    config = gs.gridspine_dir(other) / "config.json"
    stored = config.read_text()
    chosen = {**json.loads(stored), "from_dispatch": None, "from_network": str(nc)}
    config.write_text(json.dumps(chosen))
    assert gs.stage_status_for_dir(config.parent)["stale_inputs"].count("from_network")
    found, _ = gs.check_dispatch_source(third)
    assert (found.state, found.reason) == ("unknown", saved_solve.UNCHECKED)
    config.write_text(stored)
    # Nothing to judge behind a study that solved its own dispatch; no readable record says nothing.
    for record, judged_too in (({"sources": {}}, False), (None, True)):
        monkeypatch.setattr(gs, "_read_run_record", lambda src, r=record: (r, None))
        found = gs.check_dispatch_source(gs.read_config(other))
        assert (found is not None) == judged_too


def test_a_check_that_names_another_organizations_network_never_opens_it(
    _auth_db, user_and_db, study, tmp_path, monkeypatch
):
    """A check file can come in a bundle: naming another organization's network must not say whether it matches."""
    db, user = user_and_db
    now = datetime.now(UTC)
    other = Organization(
        id=uuid.uuid4(), name="Other Org (saved solve gates)", created_at=now
    )
    db.add(other)
    db.flush()
    folder = tmp_path / "other-org" / "Theirs"
    folder.mkdir(parents=True)
    theirs = Project(
        id=uuid.uuid4(),
        org_id=other.id,
        name="Theirs",
        created_by=user.id,
        storage_path=str(folder),
        created_at=now,
        updated_at=now,
    )
    db.add(theirs)
    db.commit()
    nc = folder / "network.nc"
    nc.write_bytes(b"another organization's network")
    run_dir = gs.run_dir(study)
    run_dir.mkdir(parents=True, exist_ok=True)
    judged = runs.SavedRun("current", None, runs.file_sha256(nc), ("a", "b"))
    saved_solve.write_check(run_dir, judged, nc)
    taken = replace(gs.read_config(study), from_dispatch=str(run_dir))

    opened, real = [], runs.file_sha256
    monkeypatch.setattr(
        runs, "file_sha256", lambda path: opened.append(str(path)) or real(path)
    )
    found, _ = gs.check_dispatch_source(taken)
    assert (found.state, found.reason) == ("unknown", saved_solve.GONE)
    assert not opened

    # The same check answers once the project is the study's own organization's.
    theirs.org_id = study.org_id
    db.commit()
    assert gs.check_dispatch_source(taken)[0].state == "current"
    assert opened == [str(nc)]


@pytest.mark.parametrize("state", ["none", "current", "out_of_date"])
def test_a_check_whose_network_is_gone_is_not_verified_whatever_it_recorded(
    user_and_db, study, tmp_path, state
):
    run_dir = gs.run_dir(study)
    run_dir.mkdir(parents=True, exist_ok=True)
    recorded = runs.SavedRun(state, None, "0" * 64, None)
    gone = tmp_path / "gone" / "network.nc"
    saved_solve.write_check(run_dir, recorded, gone)
    taken = replace(gs.read_config(study), from_dispatch=str(run_dir))
    found, _ = gs.check_dispatch_source(taken)
    assert (found.state, found.reason) == ("unknown", saved_solve.GONE)
    # A study whose own network file is gone is not judged: the driver refuses it, naming the file.
    own = replace(gs.read_config(study), from_network=str(gone))
    assert gs.check_dispatch_source(own) is None


@pytest.mark.parametrize("queued", [True, False])
def test_a_network_saved_between_the_check_and_the_load_is_refused(
    client, user_and_db, study, solved, monkeypatch, queued
):
    db, user = user_and_db
    gs.set_dispatch_source(db, study, {"from_project": solved.name}, user=user)
    nc = project_registry.project_dir(solved) / "network.nc"
    real = gs.run_study

    def swap(*args, **kw):
        shift(nc)
        return real(*args, **kw)

    monkeypatch.setattr(gs, "run_study", swap)
    if queued:
        job = _ok(client.post(f"/api/gridspine/{study.name}/run"))
        done = wait_job(client, job.get("id") or job["job_id"])
        assert done["status"] == "failed"
        assert done["error"].startswith("The study could not start: ") and done[
            "error"
        ].endswith("Try again.")
    else:
        moved(lambda: gs.run_pipeline(db, study, user, queued=False))
    assert not (gs.run_dir(study) / "dispatch.csv").exists()


def test_a_queued_planning_run_judges_the_solve_again_and_says_why_in_words(
    client, grid, study, user_and_db, paused_queue
):
    db, user = user_and_db
    gs.set_dispatch_source(db, study, {"from_project": "Grid"}, user=user)
    job = gs.run_pipeline(db, study, user)
    derate(client)
    save(client, "Grid")
    paused_queue.resume()
    done = wait_job(client, job.get("id") or job["job_id"])
    assert done["status"] == "failed"
    assert done["error"].startswith(
        "The saved results of the source project are out of date: "
    ), done["error"]


def test_the_edit_card_refuses_with_the_kind_and_the_read_back_does_not_judge_again(
    client, grid, study, user_and_db, monkeypatch
):
    from harness import edit_card
    from services import chat_tools

    args = {"project_id": study.name, "from_project": "Grid"}
    card = edit_card.preview("gridspine_set_dispatch_source", args)
    chat_tools.gridspine_set_dispatch_source(**args)
    with monkeypatch.context() as m:
        m.setattr(
            saved_solve,
            "require",
            lambda *a, **k: pytest.fail("the read-back judged the solve"),
        )
        stored = edit_card.ADAPTERS["gridspine_set_dispatch_source"].readback(
            args, card["rows"]
        )
        assert stored == [r["new"] for r in card["rows"]]
        gs.planned_dispatch_source(
            user_and_db[0], study, {"from_project": "Grid"}, user_and_db[1]
        )

    gs.set_dispatch_source(user_and_db[0], study, None, user=user_and_db[1])
    derate(client)
    save(client, "Grid")
    refused(lambda: edit_card.preview("gridspine_set_dispatch_source", args))


# ── a saved project that holds only an AC power flow over investment periods ──

FLOW_ONLY = f"is not solved. {AC_PF_NO_STAGES}"


@pytest.fixture
def flow_only(client, api_project, install_network, session_ctx, monkeypatch, row):
    """A project saved, before the app refused it, with a flow over investment periods and no dispatch."""
    name = api_project("staged")
    _save_with_a_flow(
        client, name, "on its own", monkeypatch, install_network, session_ctx
    )
    return row(name)


def to_flow_only(target, source):
    """Give ``target`` the saved solve of ``source``; its campus file stays."""
    theirs = project_registry.project_dir(source)
    mine = project_registry.project_dir(target)
    for name in ("network.nc", "metadata.json", "results_state.pkl"):
        (mine / name).unlink(missing_ok=True)
        if (theirs / name).is_file():
            shutil.copy(theirs / name, mine / name)


def not_solved(call):
    with pytest.raises(HTTPException) as err:
        call()
    assert err.value.status_code == 422, err.value.detail
    assert err.value.detail.endswith(FLOW_ONLY), err.value.detail
    return err.value.detail


def chosen(study, source):
    """``study`` as if it had chosen ``source`` before the app refused it."""
    nc = project_registry.project_dir(source) / "network.nc"
    gs._write_config(study, replace(gs.read_config(study), from_network=str(nc)))
    return nc


def test_the_gate_refuses_a_saved_flow_alone_in_the_words_of_the_campus_run(flow_only):
    words = not_solved(
        lambda: saved_solve.require(
            project_registry.project_dir(flow_only), flow_only.name
        )
    )
    assert words == f"Project '{flow_only.name}' {FLOW_ONLY}"


def test_picking_a_saved_flow_alone_is_refused(user_and_db, study, flow_only):
    db, user = user_and_db
    words = not_solved(
        lambda: gs.set_dispatch_source(
            db, study, {"from_project": flow_only.name}, user=user
        )
    )
    assert words == f"Project '{flow_only.name}' {FLOW_ONLY}"


def test_a_study_that_had_chosen_a_saved_flow_alone_does_not_start(
    user_and_db, study, flow_only, paused_queue
):
    db, user = user_and_db
    chosen(study, flow_only)
    before = len(paused_queue.list_jobs())
    not_solved(lambda: gs.run_pipeline(db, study, user))
    not_solved(lambda: gs.run_pipeline(db, study, user, queued=False))
    assert len(paused_queue.list_jobs()) == before


def test_the_worker_refuses_a_saved_flow_alone(study, flow_only):
    chosen(study, flow_only)
    not_solved(lambda: gs.run_study_dir(gs.gridspine_dir(study)))
    assert not (gs.run_dir(study) / "dispatch.csv").exists()


@pytest.mark.parametrize("check", [True, False], ids=["checked", "before the check"])
def test_a_study_does_not_reuse_a_dispatch_of_a_saved_flow_alone(
    user_and_db, study, flow_only, check
):
    db, user = user_and_db
    nc = chosen(study, flow_only)
    run_dir = gs.run_dir(study)
    run_dir.mkdir(parents=True, exist_ok=True)
    for name in ("dispatch.csv", "loads.csv"):  # the tables the run would have left
        (run_dir / name).write_text("hour\n")
    if check:  # as a run made on it recorded it
        saved_solve.write_check(
            run_dir, runs.SavedRun("none", None, runs.file_sha256(nc)), nc
        )
    created = gs.create_study(db, user, "Second", config=CONFIG)
    second = db.get(Project, uuid.UUID(created["id"]))
    source = {"from_dispatch": str(run_dir)}
    not_solved(lambda: gs.set_dispatch_source(db, second, source, user=user))
    gs._write_config(second, replace(gs.read_config(second), **source))
    not_solved(lambda: gs.run_pipeline(db, second, user, queued=False))
    not_solved(lambda: gs.run_study_dir(gs.gridspine_dir(second)))
    assert not (gs.run_dir(second) / "dispatch.csv").exists()


@pytest.mark.parametrize(
    "way",
    [
        lambda p: ce.draft(p, overwrite=True),
        cic.refresh_ratings,
        lambda p: ce.enqueue_run(p, RUN),
        lambda p: ce.run(p, RUN),
    ],
    ids=["draft", "ratings", "queue", "run"],
)
def test_the_campus_study_refuses_a_saved_flow_alone(hub, flow_only, paused_queue, way):
    campus = ce.campus_dir(hub) / ce.CAMPUS_FILE
    before, jobs = campus.read_bytes(), len(paused_queue.list_jobs())
    to_flow_only(hub, flow_only)
    words = not_solved(lambda: way(hub))
    assert words == f"Project 'Hub' {FLOW_ONLY}"
    assert campus.read_bytes() == before and len(paused_queue.list_jobs()) == jobs


def test_a_project_never_solved_passes_the_gate(
    client, install_network, user_and_db, study, row
):
    """Never solved is not this refusal: the gate hands "none" back, and each study says what it needs."""
    install_network(hub_network(solved=False, priced=True))
    save(client)
    project = row()
    found = saved_solve.require(project_registry.project_dir(project), "Hub")
    assert found.state == "none"
    chosen(study, project)
    assert gs.check_dispatch_source(gs.read_config(study))[0].state == "none"
