# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa: F811 - pytest fixtures are imported, then named as parameters
"""Regressions found by the shared-layer end-to-end walk
(.scratch/walkthroughs/e2e-2026-12-22/shared/)."""

import contextvars
import json
import threading
import time
import uuid

import pypsa
import pytest
import xarray as xr
from sqlalchemy import select

from db.models import Project
from harness import approvals, eventlog, history
from routers import projects, simulation
from routers import solve_queue as solve_queue_routes
from services import chat_service, chat_tools, harness_locks, solve_job_store
from services import solve_queue as sq
from services.pypsa_service import PyPSAService
from services.study_chain import mix
from tests.conftest import build_network
from tests.test_harness_eventlog_truth import (  # noqa: F401 - fixtures
    _owned,
    _reset_chat_sessions,
    _text_turn,
    _tool_turn,
    _turn,
    project,
)
from tests.test_pg13_edit_keeps_run import _solved_site
from tests.test_project_flow import site  # noqa: F401 - fixture
from tests.test_project_switch_isolation import _move, _xs
from tests.test_save_activate_during_study import _FakeStudy
from tests.test_viewer_role_gate import _grant, _member, as_user  # noqa: F401 - fixture


# ── the assistant ────────────────────────────────────────────────────────


def test_a_refused_send_does_not_restart_the_stopped_turn(project, monkeypatch):
    session = chat_service.ChatSession(owner_user_id="u")
    started, release, calls, frames = threading.Event(), threading.Event(), [], []

    def slow_read(**_):
        calls.append(1)
        started.set()
        release.wait(10)
        return {"rows": []}

    monkeypatch.setitem(chat_tools.DISPATCHERS, "list_projects", slow_read)
    context = contextvars.copy_context()
    turn = threading.Thread(
        target=lambda: context.run(
            lambda: frames.extend(
                _turn(
                    session,
                    "go",
                    _tool_turn("list_projects", {}, "a"),
                    _tool_turn("list_projects", {}, "b"),
                    _text_turn("done"),
                )
            )
        )
    )
    turn.start()
    assert started.wait(10)
    session.abort_event.set()  # POST /abort
    refused = _turn(session, "another", _text_turn("x"))
    release.set()
    turn.join(20)

    assert refused[-1] == ("session_done", {"reason": "turn_already_in_flight"})
    assert len(calls) == 1
    assert ("session_done", {"reason": "aborted"}) in frames


@pytest.mark.parametrize("char", ["\u2028", "\u2029", "\u0085"])
def test_a_pasted_line_separator_keeps_the_chat_readable(
    project,
    seeded_identity,
    char,
):
    session = _owned(seeded_identity)
    _turn(session, f"pasted{char}text", _text_turn("first"))
    _turn(session, "second", _text_turn("second"))

    turns, gap = history.read_all_turns_with_gap(project)
    assert gap == 0
    assert [t["user"] for t in turns] == [f"pasted{char}text", "second"]
    assert eventlog.jsonl_lines(f'{{"a": "x{char}y"}}\n{{"b": 1}}\n') == [
        f'{{"a": "x{char}y"}}',
        '{"b": 1}',
    ]


@pytest.mark.parametrize("char", ["\u2028", "\u2029", "\u0085"])
def test_every_log_reader_keeps_a_line_with_a_separator_whole(
    project, seeded_identity, char
):
    session = _owned(seeded_identity)
    rows = [{"seq": 1, "text": f"a{char}b"}, {"seq": 2, "text": "c"}]
    for path in (eventlog.path_for(session), approvals.path_for(session)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
            encoding="utf-8",
        )
    assert eventlog.read_events(eventlog.path_for(session)) == rows
    assert eventlog._tail(eventlog.path_for(session)) == rows
    assert approvals.read(session) == rows


# ── one netCDF lock ──────────────────────────────────────────────────────


@pytest.fixture
def netcdf_calls(monkeypatch):
    """Every netCDF read or write, with whether the process-wide lock was held."""
    calls = []
    for name in ("export_to_netcdf", "import_from_netcdf"):

        def watched(
            self, *args, _real=getattr(pypsa.Network, name), _name=name, **kwargs
        ):
            calls.append((_name, PyPSAService.get_netcdf_io_lock()._is_owned()))
            return _real(self, *args, **kwargs)

        monkeypatch.setattr(pypsa.Network, name, watched)

    def opened(*args, _real=xr.open_dataset, **kwargs):
        calls.append(("open_dataset", PyPSAService.get_netcdf_io_lock()._is_owned()))
        return _real(*args, **kwargs)

    monkeypatch.setattr(xr, "open_dataset", opened)
    return calls


def test_creating_from_a_template_holds_the_netcdf_lock(
    client, tmp_projects_dir, netcdf_calls
):
    response = client.post(
        "/api/projects/from_template/eh_microgrid", params={"name": "Locked"}
    )
    assert response.status_code == 200, response.text
    assert ("export_to_netcdf", True) in netcdf_calls
    assert not [c for c in netcdf_calls if not c[1]]


def test_the_undo_card_holds_the_netcdf_lock(
    client, install_network, tmp_projects_dir, netcdf_calls
):
    from harness import edit_card
    from services.network_undo import push_undo_snapshot

    install_network(build_network(), name="Undo")
    push_undo_snapshot()
    edit_card._undo_preview({})
    assert ("import_from_netcdf", True) in netcdf_calls
    assert not [c for c in netcdf_calls if not c[1]]


def test_the_undo_horizon_check_holds_the_netcdf_lock(
    client, install_network, tmp_projects_dir, netcdf_calls
):
    from harness import requirements
    from services.network_undo import push_undo_snapshot

    install_network(build_network(), name="Undo")
    push_undo_snapshot()
    netcdf_calls.clear()
    assert requirements._undo_moves_horizon({"digest": "x"}) is True
    assert ("import_from_netcdf", True) in netcdf_calls
    assert not [c for c in netcdf_calls if not c[1]]


@pytest.mark.parametrize("read", [mix.offered_on_disk, mix.classes_row])
def test_a_technology_mix_read_holds_the_netcdf_lock(tmp_path, netcdf_calls, read):
    build_network().export_to_netcdf(tmp_path / "network.nc")
    netcdf_calls.clear()
    read(tmp_path)
    assert ("import_from_netcdf", True) in netcdf_calls
    assert not [c for c in netcdf_calls if not c[1]]


def test_a_bundle_import_holds_the_netcdf_lock(client, api_project, netcdf_calls):
    api_project("Bundled")
    bundle = client.get("/api/projects/Bundled/bundle")
    assert bundle.status_code == 200, bundle.text
    netcdf_calls.clear()
    imported = client.post(
        "/api/projects/import_bundle",
        params={"name": "Unpacked"},
        files={"file": ("b.zip", bundle.content, "application/zip")},
    )
    assert imported.status_code == 200, imported.text
    # The reserved-bus check, the name check, then the import itself.
    assert netcdf_calls.count(("open_dataset", True)) >= 2
    assert not [c for c in netcdf_calls if not c[1]]


def test_the_unit_commitment_check_holds_the_netcdf_lock(netcdf_calls, monkeypatch):
    from services.solver import process_uc

    class NoPool(Exception):
        pass

    def no_pool(**_kwargs):
        raise NoPool

    monkeypatch.setattr(process_uc, "ProcessPoolExecutor", no_pool)
    with pytest.raises(NoPool):
        process_uc._solve_in_workers(build_network(), None, {}, [], 2)
    assert netcdf_calls == [("export_to_netcdf", True)]


# ── two users, two tabs ──────────────────────────────────────────────────


@pytest.fixture
def shared(client, api_project, _auth_db, seeded_identity, as_user):
    """`Shared`, open for its owner, with one viewer and one editor."""
    _, session_local = _auth_db
    api_project("Shared")
    assert client.post("/api/projects/Shared/activate").status_code == 200
    with session_local() as db:
        project_id = db.scalar(select(Project).where(Project.name == "Shared")).id
    people = {}
    for role in ("viewer", "editor"):
        member = _member(session_local, seeded_identity["org_id"])
        _grant(session_local, project_id, member, role, by=seeded_identity["user_id"])
        people[role] = as_user(member)
    return {"owner": client, "same_user": as_user(seeded_identity["user_id"]), **people}


def _names(client):
    return [p["name"] for p in client.get("/api/projects/").json()]


@pytest.mark.parametrize("who", ["viewer", "editor"])
def test_opening_a_project_keeps_the_lock_holders_unsaved_edit(shared, who):
    owner, other = shared["owner"], shared[who]
    assert owner.post("/api/projects/Shared/lock").status_code == 200
    assert other.post("/api/projects/Shared/activate").status_code == 200
    _move(owner, 7.0)
    edited = _xs(owner)
    assert other.get("/api/projects/Shared").status_code == 200
    assert _xs(owner) == edited


def test_opening_a_project_is_refused_when_the_holders_edit_cannot_be_saved(
    shared, monkeypatch
):
    owner, viewer = shared["owner"], shared["viewer"]
    assert owner.post("/api/projects/Shared/lock").status_code == 200
    assert viewer.post("/api/projects/Shared/activate").status_code == 200
    _move(owner, 7.0)
    edited = _xs(owner)
    # The owner's solve is running, so their edit cannot be saved.
    monkeypatch.setattr(simulation, "_solver_in_flight_ctx", lambda ctx: True)
    refused = viewer.get("/api/projects/Shared")
    assert refused.status_code == 409
    assert refused.json()["detail"]["error_kind"] == "unsaved_edits_not_saved"
    assert _xs(owner) == edited


def test_a_viewers_open_keeps_an_edit_whose_lock_has_ended(shared):
    owner, viewer = shared["owner"], shared["viewer"]
    assert owner.post("/api/projects/Shared/lock").status_code == 200
    assert viewer.post("/api/projects/Shared/activate").status_code == 200
    _move(owner, 7.0)
    edited = _xs(owner)
    assert owner.delete("/api/projects/Shared/lock").status_code == 200
    assert viewer.get("/api/projects/Shared").status_code == 200
    assert _xs(owner) == edited


def test_opening_a_solved_project_saves_its_results_and_goes_through(
    shared, monkeypatch
):
    owner, viewer = shared["owner"], shared["viewer"]
    assert owner.post("/api/projects/Shared/lock").status_code == 200
    [solved] = [
        c for c in PyPSAService._contexts.values() if c.loaded_project == "Shared"
    ]
    solved.results_unsaved = True
    saved = []
    save = projects._save_context
    monkeypatch.setattr(
        projects,
        "_save_context",
        lambda ctx, *a, **k: (saved.append(ctx), save(ctx, *a, **k))[1],
    )
    assert viewer.get("/api/projects/Shared").status_code == 200
    assert saved == [solved]


def test_opening_a_project_is_refused_when_the_holders_results_cannot_be_saved(
    shared, monkeypatch
):
    """A solve leaves results unsaved with nothing on the undo stack."""
    owner, viewer = shared["owner"], shared["viewer"]
    assert owner.post("/api/projects/Shared/lock").status_code == 200
    [solved] = [
        c for c in PyPSAService._contexts.values() if c.loaded_project == "Shared"
    ]
    assert not solved.undo.stack
    solved.results_unsaved = True

    def disk_full(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(projects, "_save_context", disk_full)
    refused = viewer.get("/api/projects/Shared")
    assert refused.status_code == 409
    assert refused.json()["detail"]["error_kind"] == "unsaved_edits_not_saved"
    assert solved.results_unsaved


def test_opening_a_project_is_refused_when_saving_the_holders_edit_fails(
    shared, monkeypatch
):
    owner, viewer = shared["owner"], shared["viewer"]
    assert owner.post("/api/projects/Shared/lock").status_code == 200
    assert viewer.post("/api/projects/Shared/activate").status_code == 200
    _move(owner, 7.0)
    edited = _xs(owner)

    def disk_full(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(projects, "_save_context", disk_full)
    refused = viewer.get("/api/projects/Shared")
    assert refused.status_code == 409
    assert refused.json()["detail"]["error_kind"] == "unsaved_edits_not_saved"
    assert _xs(owner) == edited


@pytest.mark.parametrize("who", ["viewer", "editor"])
def test_opening_a_project_is_refused_while_the_holder_solves_it(
    shared, who, monkeypatch
):
    """Also with nothing unsaved: the solve would finish on a context nobody holds."""
    owner, other = shared["owner"], shared[who]
    assert owner.post("/api/projects/Shared/lock").status_code == 200
    assert other.post("/api/projects/Shared/activate").status_code == 200
    [(key, solving)] = [
        (k, c)
        for k, c in PyPSAService._contexts.items()
        if c.loaded_project == "Shared"
    ]
    assert not solving.results_unsaved and not solving.undo.stack
    with monkeypatch.context() as running:
        running.setattr(simulation, "_solver_in_flight_ctx", lambda ctx: ctx is solving)
        refused = other.get("/api/projects/Shared")
    assert refused.status_code == 409
    assert refused.json()["detail"]["error_kind"] == "solver_in_flight"
    assert PyPSAService._contexts[key] is solving
    assert other.get("/api/projects/Shared").status_code == 200


@pytest.mark.parametrize("on_the_project", [False, True])
def test_opening_a_project_is_refused_while_the_holders_study_runs(
    shared, on_the_project
):
    """Also from a session on another project, as the clone wizard opens one."""
    owner, viewer = shared["owner"], shared["viewer"]
    assert owner.post("/api/projects/Shared/lock").status_code == 200
    if on_the_project:
        assert viewer.post("/api/projects/Shared/activate").status_code == 200
    [(key, studied)] = [
        (k, c)
        for k, c in PyPSAService._contexts.items()
        if c.loaded_project == "Shared"
    ]
    assert not studied.results_unsaved and not studied.undo.stack
    with _FakeStudy(studied.solver_state):
        refused = viewer.get("/api/projects/Shared")
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"].startswith("an FMEA sweep is running")
    assert PyPSAService._contexts[key] is studied
    assert viewer.get("/api/projects/Shared").status_code == 200


@pytest.mark.parametrize(
    "late", ["edit", "edit_in_progress", "results", "solve", "study"]
)
@pytest.mark.parametrize("edited_first", [True, False])
def test_what_the_holder_does_while_the_project_is_read_is_kept(
    shared, monkeypatch, late, edited_first
):
    owner, viewer = shared["owner"], shared["viewer"]
    assert owner.post("/api/projects/Shared/lock").status_code == 200
    assert viewer.post("/api/projects/Shared/activate").status_code == 200
    if edited_first:
        _move(owner, 7.0)
    [(key, held)] = [
        (k, c)
        for k, c in PyPSAService._contexts.items()
        if c.loaded_project == "Shared"
    ]
    release = threading.Event()
    worker = threading.Thread(target=release.wait, args=(30,), daemon=True)
    worker.start()
    read = PyPSAService.import_network_from_netcdf

    def reads_slowly(n, path):
        read(n, path)
        if late == "edit":
            held.network.buses.loc[:, "x"] = 99.0
            held.network_revision += 1
        elif late == "edit_in_progress":  # captured for undo, not counted yet
            held.undo.stack.append(object())
        elif late == "results":
            held.results_unsaved = True
        elif late == "solve":
            held.solver_state["thread"] = worker
        else:
            held.solver_state["fmea_sweep"] = {"status": "running", "thread": worker}

    with monkeypatch.context() as slow:
        slow.setattr(
            PyPSAService, "import_network_from_netcdf", staticmethod(reads_slowly)
        )
        refused = viewer.get("/api/projects/Shared")
    release.set()
    worker.join(5)
    assert refused.status_code == 409, refused.text
    detail = refused.json()["detail"]
    assert detail["error_kind"] == "project_changed_while_opening"
    assert PyPSAService._contexts[key] is held
    # The caller is not left on an empty network either.
    assert _xs(viewer) == _xs(owner)
    if late == "edit":
        assert set(_xs(owner).values()) == {99.0}
        assert viewer.get("/api/projects/Shared").status_code == 200


def test_an_open_does_not_bring_back_the_buses_the_holder_removed(shared):
    owner, viewer = shared["owner"], shared["viewer"]
    assert owner.post("/api/projects/Shared/lock").status_code == 200
    for bus in _xs(owner):
        assert owner.delete(f"/api/network/buses/{bus}").status_code == 204
    refused = viewer.get("/api/projects/Shared")
    assert refused.status_code == 409
    assert refused.json()["detail"]["error_kind"] == "unsaved_edits_not_saved"
    assert _xs(owner) == {}


def test_a_stale_tab_does_not_bring_a_renamed_or_deleted_project_back(shared):
    owner, tab = shared["owner"], shared["same_user"]
    assert tab.post("/api/projects/Shared/activate").status_code == 200
    assert (
        owner.post(
            "/api/projects/Shared/rename", json={"new_name": "Renamed"}
        ).status_code
        == 200
    )
    save = {"expect": "Shared", "rebind": True, "clear_undo": False}
    refused = tab.post("/api/projects/Shared", params=save)
    assert refused.status_code == 409
    assert refused.json()["detail"]["error_kind"] == "project_gone"
    assert _names(owner) == ["Renamed"]
    assert owner.delete("/api/projects/Renamed").status_code == 200
    assert (
        tab.post(
            "/api/projects/Renamed", params={**save, "expect": "Renamed"}
        ).status_code
        == 409
    )
    assert _names(owner) == []


def test_the_stale_tab_refusal_leaves_ordinary_saves_alone(shared):
    owner = shared["owner"]
    assert (
        owner.post("/api/projects/Shared", params={"expect": "Shared"}).status_code
        == 200
    )
    assert owner.post("/api/projects/Copy", params={"rebind": True}).status_code == 200
    assert sorted(_names(owner)) == ["Copy", "Shared"]


def test_a_cascade_delete_respects_a_childs_edit_lock(shared, monkeypatch):
    owner, editor = shared["owner"], shared["editor"]
    assert (
        editor.post(
            "/api/projects/Shared/scenarios", json={"name": "Child"}
        ).status_code
        == 201
    )
    child_id = next(
        p["id"] for p in owner.get("/api/projects/").json() if p["name"] == "Child"
    )
    assert editor.post("/api/projects/Child/activate").status_code == 200
    assert editor.post("/api/projects/Child/lock").status_code == 200
    owner.post("/api/projects/Shared/lock")
    refused = owner.delete("/api/projects/Shared", params={"cascade": True})
    assert refused.status_code == 409
    assert refused.json()["detail"]["error_kind"] == "project_locked"
    assert editor.delete("/api/projects/Child/lock").status_code == 200
    monkeypatch.setattr(harness_locks, "refuses", lambda pid: str(pid) == child_id)
    refused = owner.delete("/api/projects/Shared", params={"cascade": True})
    assert refused.status_code == 409
    assert refused.json()["detail"] == harness_locks.detail()
    assert sorted(_names(owner)) == ["Child", "Shared"]


# ── runs and reports ─────────────────────────────────────────────────────


def test_a_report_is_refused_for_a_project_that_is_not_open(
    client,
    site,
    tmp_projects_dir,
):
    site(build_network(), name="Bproj")  # never solved
    _solved_site(client, site, "Aproj")  # the open project
    for route in (
        "reports",
        "reports/generate",
        f"reports/{'f' * 16}/sections/fmea_top/regenerate",
    ):
        refused = client.post(f"/api/projects/Bproj/{route}", json={})
        assert refused.status_code == 409, refused.text
        assert refused.json()["detail"]["error_kind"] == "project_not_open"
    assert client.get("/api/projects/Bproj/reports").json() == []
    assert client.post("/api/projects/Aproj/reports", json={}).status_code == 200


@pytest.mark.parametrize(
    "kind", [sq.KIND_CAMPUS, sq.KIND_PROFILE_GEN, *sq.CHAINED_KINDS]
)
@pytest.mark.parametrize("after_restart", [False, True])
def test_run_again_keeps_the_jobs_kind(
    client,
    install_network,
    tmp_projects_dir,
    registry_key_for,
    project_storage_dir,
    monkeypatch,
    kind,
    after_restart,
):
    install_network(build_network(), name="Again")
    client.post("/api/projects/Again", params={"force": True, "rebind": True})
    sq.solve_queue.reset_for_tests()
    job = sq.SolveJob(
        id=uuid.uuid4(),
        project_id="Again",
        project_key=registry_key_for("Again"),
        storage_dir=str(project_storage_dir("Again")),
        enqueued_at=time.time(),
        kind=kind,
    )
    job.status, job.finished_at = "interrupted", time.time()
    if after_restart:  # only the row is left
        solve_job_store.record_enqueued(
            job, solver_config_json="{}", enqueued_by_user_id=None
        )
    else:
        with sq.solve_queue._lock:
            sq.solve_queue._jobs[job.id] = job
            sq.solve_queue._order.append(job.id)
    asked = []

    def enqueue(project_id, **kwargs):
        asked.append(kwargs["kind"])
        return job, True

    def located(*_args):
        raise AssertionError("only a solve needs the project's location")

    monkeypatch.setattr(sq.solve_queue, "enqueue_unique", enqueue)
    monkeypatch.setattr(solve_queue_routes, "_refuse_unlocated", located)
    response = client.post(f"/api/simulation/queue/{job.id}/requeue")
    if kind in sq.CHAINED_KINDS:
        assert response.status_code == 409
        # The chain feedback loop is refused first, under its own kind (DC 32).
        refused = {sq.KIND_CHAIN_FEEDBACK: "chain_feedback_requeue"}
        assert response.json()["detail"]["error_kind"] == refused.get(
            kind, "requeue_not_supported"
        )
        assert asked == []
    else:
        assert response.status_code == 200, response.text
        assert asked == [kind]
    sq.solve_queue.reset_for_tests()
