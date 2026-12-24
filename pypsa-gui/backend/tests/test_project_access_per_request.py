# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa: F811 - pytest fixtures are imported, then named as parameters
"""Access to a project is checked on every request.

Every request goes over HTTP with nothing bound in the test's own context
(`test_workflow_tools.baseline` binds a turn cell that `TestClient` requests
inherit, which hides what a session really resolves to).
"""

import contextvars
import json
import uuid

import pandas as pd
import pypsa
import pytest
from fastapi import HTTPException

from db.models import OrgMembership, Project, ProjectMembership, User
from routers import projects
from services import active_project, chat_tools, project_registry
from services.auth_service import resolve_session_row
from services.project_context import ProjectContext
from services.pypsa_service import PyPSAService
from settings import get_settings
from tests.conftest import install_network_into_backend
from tests.test_viewer_role_gate import (  # noqa: F401 - as_user is a fixture
    _disk,
    _grant,
    _member,
    _set_role,
    as_user,
)


@pytest.fixture
def shared(client, _auth_db, seeded_identity):
    """Two saved projects of the admin; an editor is a member of both."""
    _, session_local = _auth_db
    editor = _member(session_local, seeded_identity["org_id"])
    out = {"editor": editor, "session_local": session_local}
    for name in ("P1", "P2"):
        n = pypsa.Network()
        n.set_snapshots(pd.date_range("2026-01-01", periods=2, freq="h"))
        n.add("Bus", f"{name}_bus", v_nom=110)
        install_network_into_backend(n)
        client.post("/api/network/reset")
        install_network_into_backend(n)
        assert client.post(f"/api/projects/{name}").status_code == 200
        with session_local() as db:
            row = db.query(Project).filter_by(name=name).one()
            out[name] = str(row.id)
            out[f"{name}_dir"] = project_registry.project_dir(row)
        client.delete(f"/api/projects/{name}/lock")
        _grant(
            session_local, out[name], editor, "editor", by=seeded_identity["user_id"]
        )
    return out


def _open(http, project, how):
    r = (
        http.get(f"/api/projects/{project}")
        if how == "load"
        else http.post(f"/api/projects/{project}/activate")
    )
    assert r.status_code == 200, r.text


def _revoke(shared, how="project"):
    with shared["session_local"]() as db:
        model = ProjectMembership if how == "project" else OrgMembership
        db.query(model).filter_by(user_id=shared["editor"]).delete()
        db.commit()


def _buses(http):
    r = http.get("/api/network/buses")
    assert r.status_code == 200, r.text
    return {b["name"] for b in r.json()}


def _names(shared):
    with shared["session_local"]() as db:
        return {p.name for p in db.query(Project)}


@pytest.mark.parametrize("how", ["load", "activate"])
@pytest.mark.parametrize("revoked", ["project", "org"])
def test_a_session_without_access_is_on_an_empty_draft(
    client, as_user, shared, how, revoked
):
    _open(client, shared["P1"], "activate")
    assert (
        client.post(
            "/api/network/buses", json={"name": "unsaved", "v_nom": 1}
        ).status_code
        == 201
    )
    http = as_user(shared["editor"])
    _open(http, shared["P1"], how)
    _revoke(shared, revoked)
    (shared["P1_dir"] / "chat.jsonl").write_text(
        json.dumps({"user": "later", "assistant": "x"}) + "\n"
    )

    for _ in range(2):
        assert not _buses(http) & {"P1_bus", "unsaved"}
        assert "later" not in http.get("/api/chat/history").text
        assert "later" not in http.get("/api/chat/export").text
    http.post("/api/network/buses", json={"name": "stray", "v_nom": 1})
    http.post("/api/projects/Copy", params={"rebind": True})

    assert (shared["P1_dir"] / "chat.jsonl").exists()
    for copy in shared["P1_dir"].parent.glob("Copy*"):
        assert not (copy / "chat.jsonl").exists()
    assert _buses(client) == {"P1_bus", "unsaved"}  # the owner's work is intact


def test_access_is_checked_after_switching_projects(as_user, shared):
    http = as_user(shared["editor"])
    _open(http, shared["P1"], "load")
    _open(http, shared["P2"], "activate")
    _revoke(shared)
    assert _buses(http) == set()


@pytest.mark.parametrize("before", [None, "P2"])
def test_a_load_that_fails_partway_leaves_no_project_open(as_user, shared, before):
    http = as_user(shared["editor"])
    if before:
        _open(http, shared[before], "activate")
    (shared["P1_dir"] / "user_ts.json").write_text("{broken")
    disk = _disk(shared["P1_dir"])
    with pytest.raises(json.JSONDecodeError):
        http.get(f"/api/projects/{shared['P1']}")
    held = [
        k for k, c in PyPSAService._contexts.items() if c.project_uuid == shared["P1"]
    ]
    assert not [k for k in held if active_project.is_scratch_key(k)]
    assert _buses(http) == ({"P2_bus"} if before else set())
    assert http.post("/api/projects/P1").status_code != 200
    assert _disk(shared["P1_dir"]) == disk


@pytest.mark.parametrize("target", ["P1", "Copy"])
def test_a_save_checks_access_to_its_source(
    client, as_user, shared, monkeypatch, target
):
    """The save's own check, on its own."""
    http = as_user(shared["editor"])
    _open(http, shared["P1"], "load")
    _revoke(shared)
    before = _disk(shared["P1_dir"]), _names(shared)
    monkeypatch.setattr(
        active_project,
        "_authorized_active_project",
        lambda db, s: db.get(Project, uuid.UUID(shared["P1"])),
    )
    r = http.post(f"/api/projects/{target}", params={"rebind": True})
    assert r.status_code == 404, r.text
    assert (_disk(shared["P1_dir"]), _names(shared)) == before


def test_a_save_finds_its_source_by_id(as_user, shared, monkeypatch):
    http = as_user(shared["editor"])
    _open(http, shared["P1"], "load")
    [held] = [
        c for c in PyPSAService._contexts.values() if c.project_uuid == shared["P1"]
    ]
    held.loaded_project = "P2"
    with shared["session_local"]() as db:
        db.query(ProjectMembership).filter_by(
            user_id=shared["editor"], project_id=uuid.UUID(shared["P1"])
        ).delete()
        db.commit()
    before = _disk(shared["P2_dir"])
    monkeypatch.setattr(
        active_project,
        "_authorized_active_project",
        lambda db, s: db.get(Project, uuid.UUID(shared["P1"])),
    )
    assert http.post("/api/projects/P2").status_code == 404
    assert _disk(shared["P2_dir"]) == before


def test_a_downgraded_editor_reads_but_cannot_write(as_user, shared):
    http = as_user(shared["editor"])
    _open(http, shared["P1"], "load")
    _set_role(shared["session_local"], shared["P1"], shared["editor"], "viewer")
    assert _buses(http) == {"P1_bus"}
    assert (
        http.post("/api/network/buses", json={"name": "b", "v_nom": 1}).status_code
        == 403
    )


def test_a_disabled_account_is_signed_out(as_user, shared):
    http = as_user(shared["editor"])
    _open(http, shared["P1"], "load")
    with shared["session_local"]() as db:
        db.get(User, shared["editor"]).status = "disabled"
        db.commit()
    assert http.get("/api/network/buses").status_code == 401


def test_an_unsaved_draft_survives_repeated_requests(as_user, shared):
    http = as_user(shared["editor"])
    _open(http, shared["P1"], "load")
    assert http.post("/api/network/reset").status_code == 200
    assert (
        http.post("/api/network/buses", json={"name": "draft", "v_nom": 1}).status_code
        == 201
    )
    for _ in range(3):
        assert _buses(http) == {"draft"}


def test_evicting_contexts_never_writes_an_older_copy_over_a_project(
    client, as_user, shared, monkeypatch
):
    http = as_user(shared["editor"])
    _open(http, shared["P1"], "load")
    _open(http, shared["P2"], "activate")
    _open(client, shared["P1"], "load")
    assert (
        client.post(
            "/api/network/buses", json={"name": "newer", "v_nom": 1}
        ).status_code
        == 201
    )
    assert client.post("/api/projects/P1").status_code == 200
    # Signed out, so the cap applies to this session's slot too.
    assert http.post("/api/auth/logout").status_code < 300
    # One over the cap, so only the context used longest ago is written back.
    monkeypatch.setattr(PyPSAService, "RESIDENT_CAP", len(PyPSAService._contexts) - 1)
    PyPSAService._evict_if_over_cap()
    n = pypsa.Network(shared["P1_dir"] / "network.nc")
    assert "newer" in n.buses.index


def test_the_process_foreground_stays_in_place(as_user, shared):
    n = pypsa.Network()
    n.add("Bus", "foreground")
    PyPSAService._active = held = ProjectContext(
        network=n, loaded_project="P1", org_id="o", project_uuid=shared["P1"]
    )
    assert _buses(as_user(shared["editor"])) == set()
    assert PyPSAService._active is held


def test_a_draft_slot_holds_only_drafts(as_user, shared):
    http = as_user(shared["editor"])
    assert _buses(http) == set()
    with shared["session_local"]() as db:
        raw = http.cookies.get(get_settings().session_cookie_name)
        slot = active_project.scratch_key(resolve_session_row(db, raw))
    [saved] = [
        c for c in PyPSAService._contexts.values() if c.project_uuid == shared["P1"]
    ]
    PyPSAService._contexts[slot] = saved
    assert _buses(http) == set()
    assert PyPSAService._contexts[saved.registry_key] is saved


def test_discarding_a_slot_reads_it_under_the_registry_lock(monkeypatch):
    """A draft registered just before the lock is taken stays."""
    draft = ProjectContext(network=pypsa.Network())
    bound = ProjectContext(network=pypsa.Network(), project_uuid=str(uuid.uuid4()))
    lock = PyPSAService._registry_lock

    class DraftArrives:
        def __enter__(self):
            PyPSAService._contexts["scratch:x"] = draft
            return lock.__enter__()

        def __exit__(self, *exc):
            return lock.__exit__(*exc)

    monkeypatch.setitem(PyPSAService._contexts, "scratch:x", bound)
    monkeypatch.setattr(PyPSAService, "_registry_lock", DraftArrives())
    PyPSAService.discard_bound_scratch("scratch:x")
    assert PyPSAService._contexts["scratch:x"] is draft


def test_dropping_a_project_unbinds_the_foreground_not_the_request(monkeypatch):
    def bound(name):
        return ProjectContext(
            network=pypsa.Network(),
            loaded_project=name,
            org_id="o",
            project_uuid=str(uuid.uuid4()),
        )

    foreground, mine = bound("P1"), bound("P2")
    monkeypatch.setattr(PyPSAService, "_active", foreground)

    def request():
        PyPSAService.bind_request_scope(mine, None, None)
        PyPSAService.drop(foreground.registry_key)

    contextvars.copy_context().run(request)
    assert (foreground.loaded_project, mine.loaded_project) == (None, "P2")


def test_a_copy_takes_its_side_files_from_the_project_itself(client, shared):
    """By identity, not by name."""
    with shared["session_local"]() as db:
        user = db.query(User).filter(User.id != shared["editor"]).first()
        where = projects._save_source_dir
        by_id = where("P2", db, user, project_uuid=shared["P1"])
        assert by_id == shared["P1_dir"]
        assert where("P2", db, user, project_uuid=str(uuid.uuid4())) is None
        assert where("P2", db, user) == shared["P2_dir"]
        # No user: a background save, as before.
        flat = projects._safe_project_dir("P2")
        assert where("P2", project_uuid=shared["P1"]) == flat
        assert where("P2", db, project_uuid=shared["P1"]) == flat
        assert where("P2", user=user, project_uuid=shared["P1"]) == flat


@pytest.mark.parametrize("source, carried", [("P1", True), ("deleted", False)])
def test_side_files_come_only_from_a_source_that_exists(
    client, shared, tmp_path, source, carried
):
    """A deleted source has none to carry."""
    for name in ("P1", "P2"):
        (shared[f"{name}_dir"] / "layout.json").write_text(json.dumps({"of": name}))
    [ctx] = [
        c for c in PyPSAService._contexts.values() if c.project_uuid == shared["P2"]
    ]
    (tmp_path / "copy").mkdir()
    with shared["session_local"]() as db:
        user = db.query(User).filter(User.id != shared["editor"]).first()
        warning = projects._carry_sidecars_on_move(
            ctx,
            loaded="P2",
            name="Copy",
            rebind=False,
            dest=tmp_path / "copy",
            db=db,
            user=user,
            source_uuid=shared.get(source, str(uuid.uuid4())),
        )
    assert (warning is None) == carried
    side_file = tmp_path / "copy" / "layout.json"
    if carried:
        assert json.loads(side_file.read_text()) == {"of": "P1"}
    else:
        assert not side_file.exists()


def test_no_process_foreground_is_nothing_to_adopt(monkeypatch):
    monkeypatch.setattr(PyPSAService, "_active", None)
    assert PyPSAService.adopt_process_foreground() is None


def test_a_save_whose_access_ends_midway_still_reports_the_save(
    client, shared, monkeypatch
):
    """The network is on disk by then; only the side files stay behind."""
    _open(client, shared["P1"], "load")
    (shared["P1_dir"] / "layout.json").write_text("{}")
    carry = projects._carry_sidecars_on_move

    def refused(*args, **kwargs):
        raise HTTPException(404, "gone")

    def access_ends_first(*args, **kwargs):
        with monkeypatch.context() as m:
            m.setattr(projects, "_source_project", refused)
            return carry(*args, **kwargs)

    monkeypatch.setattr(projects, "_carry_sidecars_on_move", access_ends_first)
    r = client.post("/api/projects/Copy", params={"rebind": True})
    assert r.status_code == 200, r.text
    assert r.json()["side_files_warning"].startswith(
        "“Copy” was saved, but without the chat"
    )
    with shared["session_local"]() as db:
        copy = project_registry.project_dir(
            db.query(Project).filter_by(name="Copy").one()
        )
    assert (copy / "network.nc").exists()
    assert not (copy / "layout.json").exists()


@pytest.mark.parametrize("late", ["nothing", "edit", "edit_and_save", "solved"])
def test_a_load_keeps_work_in_a_context_opened_during_the_read(
    client, as_user, shared, monkeypatch, late
):
    """The project was in nobody's memory when the load began, and another
    member opened it while the file was being read."""
    _open(client, shared["P1"], "activate")
    r = client.post("/api/network/buses", json={"name": "saved", "v_nom": 1})
    assert r.status_code == 201, r.text  # the saved edit counter is not 0
    assert client.post("/api/projects/P1").status_code == 200
    _open(client, shared["P2"], "activate")
    client.delete("/api/projects/P1/lock")
    http = as_user(shared["editor"])
    [key] = [
        k for k, c in PyPSAService._contexts.items() if c.project_uuid == shared["P1"]
    ]
    PyPSAService._contexts.pop(key)
    restore, opened = projects._restore_results_state, []

    def restores_slowly(*args, **kwargs):
        out = restore(*args, **kwargs)
        if not opened:
            opened.append(True)
            _open(client, shared["P1"], "activate")
            opened.append(PyPSAService._contexts[key])
            if late == "solved":  # as the queue: saved, no edit counted
                held = opened[1].network
                held.add("Bus", "late")
                held.export_to_netcdf(shared["P1_dir"] / "network.nc")
            elif late != "nothing":
                r = client.post("/api/network/buses", json={"name": "late", "v_nom": 1})
                assert r.status_code == 201, r.text
            if late == "edit_and_save":
                assert client.post("/api/projects/P1").status_code == 200
        return out

    monkeypatch.setattr(projects, "_restore_results_state", restores_slowly)
    r = http.get(f"/api/projects/{shared['P1']}")
    if late == "nothing":
        assert r.status_code == 200, r.text
        assert _buses(http) == {"P1_bus", "saved"}
        return
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["error_kind"] == "project_changed_while_opening"
    assert PyPSAService._contexts[key] is opened[1]
    assert _buses(client) == {"P1_bus", "saved", "late"}
    assert _buses(http) == set()  # refused, so nothing is open


@pytest.mark.parametrize("tool", ["load", "activate", "create"])
def test_a_project_a_chat_tool_opened_is_active_on_the_next_request(
    client, shared, seeded_identity, monkeypatch, tmp_path, tool
):
    _open(client, shared["P2"], "load")
    template = tmp_path / "3bus"
    template.mkdir()
    n = pypsa.Network()
    n.add("Bus", "template_bus")
    n.export_to_netcdf(str(template / "network.nc"))
    monkeypatch.setattr(projects, "_PROJECT_TEMPLATES_DIR", tmp_path)
    call = {
        "load": lambda: chat_tools.load_project(shared["P1"]),
        "activate": lambda: chat_tools.activate_project(shared["P1"]),
        "create": lambda: chat_tools.create_project_from_template("3bus", "Made"),
    }[tool]

    raw = client.cookies.get(get_settings().session_cookie_name)
    with shared["session_local"]() as db:
        row = resolve_session_row(db, raw)
        ctx, slot = active_project.resolve_for_session(db, row)
        session_id, scratch = row.id, active_project.scratch_key(row)

    def turn():  # bound as a chat turn's tools are, in a context of its own
        PyPSAService.bind_request_scope(ctx, slot, scratch)
        PyPSAService.bind_turn_cell()
        chat_tools.set_acting_user(seeded_identity["user_id"])
        chat_tools.set_acting_session(session_id)
        call()
        # What the rest of the turn writes goes to the opened project's slot.
        opened = PyPSAService.get_active_context()
        assert PyPSAService._request_slot.get() == opened.registry_key

    contextvars.copy_context().run(turn)

    expected = "template_bus" if tool == "create" else "P1_bus"
    assert _buses(client) == {expected}
    assert (
        client.post(
            "/api/network/buses", json={"name": "after", "v_nom": 1}
        ).status_code
        == 201
    )
    assert _buses(client) == {expected, "after"}
    meta = client.get("/api/network/meta").json()
    assert meta["loaded_project"] == ("Made" if tool == "create" else "P1")


def test_a_complete_copy_reports_no_missing_side_files(client, shared):
    _open(client, shared["P1"], "load")
    (shared["P1_dir"] / "layout.json").write_text("{}")
    r = client.post("/api/projects/Copy", params={"rebind": True})
    assert r.status_code == 200, r.text
    assert "side_files_warning" not in r.json()


def test_a_load_completes_when_the_project_leaves_memory_during_the_read(
    client, as_user, shared, monkeypatch
):
    _open(client, shared["P1"], "activate")
    http = as_user(shared["editor"])
    [key] = [
        k for k, c in PyPSAService._contexts.items() if c.project_uuid == shared["P1"]
    ]
    restore = projects._restore_results_state

    def leaves_meanwhile(*args, **kwargs):
        PyPSAService._contexts.pop(key, None)
        return restore(*args, **kwargs)

    monkeypatch.setattr(projects, "_restore_results_state", leaves_meanwhile)
    _open(http, shared["P1"], "load")
    assert _buses(http) == {"P1_bus"}


def test_a_copy_locks_the_reports_of_the_project_itself(client, shared, monkeypatch):
    """By identity, not by name."""
    _open(client, shared["P1"], "activate")
    [ctx] = [
        c for c in PyPSAService._contexts.values() if c.project_uuid == shared["P1"]
    ]
    monkeypatch.setattr(ctx, "loaded_project", "P2")
    guard, sources = projects._reports_copy_guard, []

    def recorded(src=None, dst=None, **kwargs):
        sources.append(src)
        return guard(src, dst, **kwargs)

    monkeypatch.setattr(projects, "_reports_copy_guard", recorded)
    r = client.post("/api/projects/Copy")
    assert r.status_code == 200, r.text
    assert len(sources) >= 2  # the early refusal and the save itself
    assert set(sources) == {shared["P1_dir"]}


def test_a_project_deleted_during_the_read_is_not_found(as_user, shared, monkeypatch):
    http = as_user(shared["editor"])
    restore = projects._restore_results_state
    reset = PyPSAService.reset_network
    contexts = []

    def deleted_meanwhile(*args, **kwargs):
        (shared["P1_dir"] / "network.nc").unlink()
        return restore(*args, **kwargs)

    def recorded(*args, **kwargs):
        reset(*args, **kwargs)
        contexts.append(PyPSAService.get_active_context())

    monkeypatch.setattr(projects, "_restore_results_state", deleted_meanwhile)
    monkeypatch.setattr(PyPSAService, "reset_network", recorded)
    assert http.get(f"/api/projects/{shared['P1']}").status_code == 404
    assert _buses(http) == set()
    # The request ends on an empty context that belongs to no project.
    assert contexts[-1].project_uuid is None
    assert contexts[-1].loaded_project is None


def test_the_unit_size_routes_hold_the_projects_own_access(
    client, as_user, shared, seeded_identity
):
    """`{name}` in `/api/simulation/unit_size/{component}/{name}` is a plant of the session's open project (E4-56):
    who may not see the project gets neither route, who may only read it sets nothing."""
    from fastapi.testclient import TestClient

    import main

    _open(client, shared["P1"], "activate")
    plant = {"name": "plant", "bus": "P1_bus", "p_nom": 40.0}
    assert client.post("/api/network/generators", json=plant).status_code == 201
    url = "/api/simulation/unit_size/Generator/plant"

    def put(http, value, was):
        return http.put(url, json={"unit_mw": value, "was": was}).status_code

    def size():
        r = client.get(url)
        assert r.status_code == 200, r.text
        return r.json()["unit_mw"]

    # In the organisation, but not in the project.
    session_local, org = shared["session_local"], seeded_identity["org_id"]
    outsider = as_user(_member(session_local, org))
    assert outsider.post(f"/api/projects/{shared['P1']}/activate").status_code == 404
    assert outsider.get(url).status_code == 404
    assert put(outsider, 10.0, None) == 404 and size() is None

    editor = as_user(shared["editor"])
    _open(editor, shared["P1"], "activate")
    assert put(editor, 10.0, None) == 200 and size() == 10.0

    # Made a viewer in the same open session: reads it, sets nothing.
    _set_role(session_local, shared["P1"], shared["editor"], "viewer")
    assert editor.get(url).json()["unit_mw"] == 10.0
    assert put(editor, 20.0, 10.0) == 403 and size() == 10.0

    # Taken off the project in the same open session: neither.
    _revoke(shared)
    assert editor.get(url).status_code == 404
    assert put(editor, 20.0, 10.0) == 404 and size() == 10.0

    with TestClient(main.app) as nobody:
        assert nobody.get(url).status_code == 401
        assert put(nobody, 20.0, 10.0) in (401, 403) and size() == 10.0
