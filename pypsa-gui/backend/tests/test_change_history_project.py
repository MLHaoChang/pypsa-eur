"""The change history shows the edits of the project you are working on."""

from __future__ import annotations

import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import main
from services import change_log_service as history
from services import chat_tools
from services.pypsa_service import PyPSAService
from tests.conftest import attach_session
from tests.test_viewer_role_gate import _grant, _member

URL = "/api/changelog/"


@pytest.fixture(autouse=True)
def _empty_history(reset_backend):
    history.clear()
    # conftest binds an acting user for tests that call tools without a request;
    # these requests carry their own.
    chat_tools.set_acting_user(None)
    yield
    history.clear()


@pytest.fixture
def world(client, _auth_db, seeded_identity):
    """The admin with two saved projects, and two members of the same workspace."""
    _engine, session_local = _auth_db
    projects = {}
    for name in ("HistA", "HistB"):
        _draft(client)
        _bus(client, f"{name}_bus")
        r = client.post(f"/api/projects/{name}", params={"force": True, "rebind": True})
        assert r.status_code == 200, r.text
        rows = client.get("/api/projects/").json()
        projects[name] = next(p for p in rows if p["name"] == name)["id"]
    history.clear()

    opened = []

    def member():
        uid = _member(session_local, seeded_identity["org_id"])
        c = TestClient(main.app)
        c.__enter__()
        opened.append(c)
        return SimpleNamespace(id=uid, http=attach_session(c, session_local, uid))

    def grant(project, who, role):
        by = seeded_identity["user_id"]
        _grant(session_local, projects[project], who.id, role, by=by)

    yield SimpleNamespace(
        admin=client,
        admin_id=str(seeded_identity["user_id"]),
        org=str(seeded_identity["org_id"]),
        ids=projects,
        member=member,
        grant=grant,
    )
    for c in opened:
        c.__exit__(None, None, None)


def _draft(c):
    r = c.post("/api/network/reset")
    assert r.status_code < 300, r.text


def _bus(c, name):
    r = c.post("/api/network/buses", json={"name": name, "v_nom": 380.0})
    assert r.status_code in (200, 201), r.text


def _open(c, project):
    r = c.post(f"/api/projects/{project}/activate")
    assert r.status_code == 200, r.text


def _seen(c) -> str:
    r = c.get(URL)
    assert r.status_code == 200, r.text
    return r.text


def _stored(name):
    return next(e for e in history.get_all() if e["name"] == name)


# ── what is stored ───────────────────────────────────────────────────────────


def test_an_entry_stores_its_project_and_author(world):
    _open(world.admin, "HistA")
    _bus(world.admin, "stored_bus")
    entry = _stored("stored_bus")
    assert entry["project_id"] == world.ids["HistA"]
    assert entry["user_id"] == world.admin_id


def test_a_draft_entry_stores_its_author_and_no_project(world):
    _draft(world.admin)
    _bus(world.admin, "draft_bus")
    entry = _stored("draft_bus")
    assert entry["project_id"] is None
    assert entry["user_id"] == world.admin_id


def test_an_assistant_edit_stores_the_person_it_acts_for():
    previous = chat_tools.acting_user_id()
    chat_tools.set_acting_user("person-1")
    try:
        history.log("update", "Bus", "assistant_bus", "edit")
    finally:
        chat_tools.set_acting_user(previous)
    assert _stored("assistant_bus")["user_id"] == "person-1"


# ── reading ──────────────────────────────────────────────────────────────────


def test_a_drafts_edits_go_with_it_when_it_is_first_saved(world):
    _draft(world.admin)
    _bus(world.admin, "drafted_bus")
    r = world.admin.post("/api/projects/HistNew", params={"rebind": True})
    assert r.status_code == 200, r.text
    assert "drafted_bus" in _seen(world.admin)
    _draft(world.admin)
    assert "drafted_bus" not in _seen(world.admin)


def test_a_new_draft_does_not_show_the_entries_of_the_old_one(world):
    _draft(world.admin)
    _bus(world.admin, "dropped_bus")
    _draft(world.admin)
    assert "dropped_bus" not in _seen(world.admin)


def test_the_history_follows_the_open_project(world):
    _open(world.admin, "HistA")
    _bus(world.admin, "bus_in_a")
    _open(world.admin, "HistB")
    _bus(world.admin, "bus_in_b")
    seen = _seen(world.admin)
    assert "bus_in_b" in seen and "bus_in_a" not in seen
    _open(world.admin, "HistA")
    seen = _seen(world.admin)
    assert "bus_in_a" in seen and "bus_in_b" not in seen


def test_a_member_reads_the_history_of_the_project_they_open(world):
    one = world.member()
    world.grant("HistA", one, "viewer")
    _open(world.admin, "HistA")
    _bus(world.admin, "bus_in_a")
    _open(world.admin, "HistB")
    _bus(world.admin, "bus_in_b")
    _open(one.http, "HistA")
    seen = _seen(one.http)
    assert "bus_in_a" in seen
    assert "bus_in_b" not in seen and "HistB" not in seen


def test_a_member_with_no_project_open_reads_their_own_draft(world):
    one, two = world.member(), world.member()
    _open(world.admin, "HistA")
    _bus(world.admin, "bus_in_a")
    _draft(one.http)
    _bus(one.http, "draft_of_one")
    _draft(two.http)
    _bus(two.http, "draft_of_two")
    seen = _seen(one.http)
    assert "draft_of_one" in seen
    assert "draft_of_two" not in seen and "bus_in_a" not in seen
    assert "draft_of_one" not in _seen(world.admin)
    _draft(world.admin)
    assert "bus_in_a" not in _seen(world.admin)


def test_an_entry_with_neither_project_nor_author_is_not_shown(world):
    with history._lock:
        history._entries.append(
            history.LogEntry(
                id=0,
                timestamp="",
                action="update",
                component_type="Bus",
                name="unowned",
                description="",
                org_id=world.org,
            )
        )
    _draft(world.admin)
    assert "unowned" not in _seen(world.admin)
    _open(world.admin, "HistA")
    assert "unowned" not in _seen(world.admin)
    assert history.entries_for(None, None) == []


def test_the_history_reads_through_the_project_access_check(world, monkeypatch):
    from services import project_acl

    _open(world.admin, "HistA")
    _bus(world.admin, "bus_in_a")
    monkeypatch.setattr(project_acl, "accessible_project_ids", lambda *a: set())
    assert world.admin.get(URL).json() == []
    assert world.admin.delete(URL).status_code == 204
    assert _stored("bus_in_a")


def test_the_assistant_reads_the_same_history(world, monkeypatch):
    from routers import changelog

    seen = []
    monkeypatch.setattr(chat_tools, "_route", lambda h, *a, **k: seen.append(h) or [])
    chat_tools.audit_log()
    chat_tools.clear_audit_log()
    assert seen == [changelog.get_changelog, changelog.clear_changelog]


# ── clearing ─────────────────────────────────────────────────────────────────


def test_clearing_empties_the_open_project_only(world):
    _draft(world.admin)
    _bus(world.admin, "draft_bus")
    _open(world.admin, "HistA")
    _bus(world.admin, "bus_in_a")
    _open(world.admin, "HistB")
    _bus(world.admin, "bus_in_b")
    assert world.admin.delete(URL).status_code == 204
    names = [e["name"] for e in history.get_all()]
    assert "bus_in_b" not in names
    assert "bus_in_a" in names and "draft_bus" in names


def test_clearing_a_draft_empties_the_callers_draft_only(world):
    one, two = world.member(), world.member()
    _open(world.admin, "HistA")
    _bus(world.admin, "bus_in_a")
    for who, name in ((one, "draft_of_one"), (two, "draft_of_two")):
        _draft(who.http)
        _bus(who.http, name)
    assert one.http.delete(URL).status_code == 204
    names = [e["name"] for e in history.get_all()]
    assert "draft_of_one" not in names
    assert "draft_of_two" in names and "bus_in_a" in names


@pytest.mark.parametrize(("role", "status"), [("viewer", 403), ("editor", 204)])
def test_clearing_needs_the_right_to_edit(world, role, status):
    one = world.member()
    world.grant("HistA", one, role)
    _open(world.admin, "HistA")
    _bus(world.admin, "bus_in_a")
    _open(one.http, "HistA")
    r = one.http.delete(URL)
    assert r.status_code == status, r.text
    kept = "bus_in_a" in [e["name"] for e in history.get_all()]
    assert kept is (status == 403)


# ── an entry about a project that is not the open one ────────────────────────


def _scenario(c, w):
    r = c.post("/api/projects/HistB/scenarios", json={"name": "HistB_s"})
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


def _describe(c, w):
    r = c.patch("/api/projects/HistB/scenario", json={"description": "x"})
    assert r.status_code == 200, r.text


def _settings(c, w):
    r = c.patch(
        "/api/projects/HistB/settings", json={"derive_lengths_from_geometry": True}
    )
    assert r.status_code == 200, r.text


def _rename(c, w):
    r = c.post("/api/projects/HistB/rename", json={"new_name": "HistB2"})
    assert r.status_code == 200, r.text


def _delete(c, w):
    r = c.delete("/api/projects/HistB")
    assert r.status_code == 200, r.text


def _bundle(c, w):
    assert c.get("/api/projects/HistB/bundle").status_code == 200


def _workbook(c, w):
    assert c.get("/api/projects/HistB/workbook").status_code == 200


def _snapshot(c, w):
    r = c.post("/api/projects/HistB/snapshots", json={"label": "s"})
    assert r.status_code in (200, 201), r.text
    sid = r.json()["id"]
    assert c.delete(f"/api/projects/HistB/snapshots/{sid}").status_code == 204


def _restore(c, w):
    r = c.post("/api/projects/HistB/snapshots", json={"label": "s"})
    assert r.status_code in (200, 201), r.text
    r = c.post(f"/api/projects/HistB/snapshots/{r.json()['id']}/restore")
    assert r.status_code == 200, r.text


def _copy(c, w):
    r = c.post("/api/projects/HistB", params={"force": True})
    assert r.status_code == 200, r.text


@pytest.mark.parametrize(
    "act",
    [
        _scenario,
        _describe,
        _settings,
        _rename,
        _delete,
        _bundle,
        _workbook,
        _snapshot,
        _restore,
        _copy,
    ],
)
def test_an_entry_belongs_to_the_project_it_is_about(world, act):
    _open(world.admin, "HistA")
    history.clear()
    owner = act(world.admin, world) or world.ids["HistB"]
    entries = history.get_all()
    assert entries
    assert {e["project_id"] for e in entries} == {owner}, entries


def test_a_background_read_logs_under_its_own_project(world, tmp_path):
    from routers.projects import _hydrate_context_from_disk

    src = tmp_path / "p"
    src.mkdir()
    PyPSAService.export_network_to_netcdf(
        PyPSAService.get_network(), src / "network.nc"
    )
    (src / "user_ts.json").write_text("{")
    (src / "results_state.pkl").write_bytes(b"x")
    _open(world.admin, "HistA")
    history.clear()
    ctx = PyPSAService.build_context()
    ctx.project_uuid = world.ids["HistB"]
    _hydrate_context_from_disk(ctx, src, "HistB")
    fresh = PyPSAService.build_context()
    with history.owning_project(world.org, world.ids["HistB"]):
        _hydrate_context_from_disk(fresh, src, "HistB")
    entries = history.get_all()
    assert len(entries) == 4
    assert {e["project_id"] for e in entries} == {world.ids["HistB"]}


def test_opening_a_project_logs_what_it_read_under_that_project(world, _auth_db):
    from db.models import Project
    from services import project_registry

    _open(world.admin, "HistA")
    _engine, session_local = _auth_db
    with session_local() as db:
        row = db.get(Project, uuid.UUID(world.ids["HistB"]))
        folder = Path(project_registry.project_dir(row))
        PyPSAService.drop(project_registry.registry_key(row))
    (folder / "user_ts.json").write_text("{")
    history.clear()
    _open(world.admin, "HistB")
    entries = [e for e in history.get_all() if e["action"] == "warn"]
    assert entries
    assert {e["project_id"] for e in entries} == {world.ids["HistB"]}


def test_a_queued_solve_logs_under_the_project_it_solves():
    from services.solve_queue import _owning_org

    history.set_author("someone")
    with _owning_org("org-a:1234", "person-1"):
        history.log("save", "Project", "P1", "bound")
    entry = _stored("P1")
    assert (entry["org_id"], entry["project_id"]) == ("org-a", "1234")
    assert entry["user_id"] == "person-1"


def test_a_save_the_server_makes_has_no_author(world):
    _open(world.admin, "HistA")
    ctx = PyPSAService.get_context(f"{world.org}:{world.ids['HistA']}")
    assert ctx is not None
    history.clear()
    history.set_author("someone")
    assert PyPSAService._save_evicted_ctx(ctx.registry_key, ctx)
    (entry,) = history.get_all()
    assert (entry["project_id"], entry["user_id"]) == (world.ids["HistA"], None)


def test_the_answer_keeps_its_fields(world):
    _open(world.admin, "HistA")
    _bus(world.admin, "bus_in_a")
    assert set(world.admin.get(URL).json()[0]) == {
        "id",
        "timestamp",
        "action",
        "component_type",
        "name",
        "description",
        "org_id",
    }
