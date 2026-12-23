# ruff: noqa: F811 - pytest fixtures are imported, then named as parameters
"""The edit record, the notes of use and the replaced-project refusal over HTTP."""

from __future__ import annotations

import threading

import pytest

from services import context_use as cu
from services import dirty_state
from services.pypsa_service import PyPSAService
from tests.test_project_access_per_request import _open, shared  # noqa: F401
from tests.test_viewer_role_gate import as_user  # noqa: F401


@pytest.fixture
def opened(client, as_user, shared, seeded_identity):
    """The admin and the editor on one project's context."""
    _open(client, shared["P1"], "activate")
    http = as_user(shared["editor"])
    _open(http, shared["P1"], "activate")
    yield {
        "a": client,
        "b": http,
        "ctx": _ctx(shared),
        "shared": shared,
        "a_id": str(seeded_identity["user_id"]),
        "b_id": str(shared["editor"]),
    }
    assert cu._NOTES == []


def _ctx(shared, name="P1"):
    [held] = [
        c for c in PyPSAService._contexts.values() if c.project_uuid == shared[name]
    ]
    return held


def _bus(http, name):
    return http.post("/api/network/buses", json={"name": name, "v_nom": 1})


def _retire(ctx, *, slot=True):
    """What a Save As by somebody else will do."""
    with PyPSAService._registry_lock:
        ctx.retired_by = cu.Work("somebody")
        if slot:
            for key in [k for k, c in PyPSAService._contexts.items() if c is ctx]:
                del PyPSAService._contexts[key]


def _kind(r):
    body = r.json()
    assert r.status_code == 409, r.text
    assert body["code"] == body["detail"]["error_kind"]
    return body["code"]


# ── Who has unsaved edits ─────────────────────────────────────────────────────


def test_an_opened_project_has_nobody_and_each_edit_names_its_user(opened):
    ctx = opened["ctx"]
    assert cu.unsaved_by(ctx) == frozenset()
    assert _bus(opened["a"], "x").status_code == 201
    assert cu.unsaved_by(ctx) == {opened["a_id"]}
    opened["a"].delete(f"/api/projects/{opened['shared']['P1']}/lock")
    assert _bus(opened["b"], "y").status_code == 201
    assert cu.unsaved_by(ctx) == {opened["a_id"], opened["b_id"]}


@pytest.mark.parametrize("clear_undo", [True, False])
def test_a_save_into_the_own_folder_clears_the_users(opened, clear_undo):
    _bus(opened["a"], "x")
    r = opened["a"].post(
        "/api/projects/P1", params={"clear_undo": clear_undo, "expect": "P1"}
    )
    assert r.status_code == 200, r.text
    assert cu.unsaved_by(opened["ctx"]) - {cu.UNKNOWN} == set()
    if clear_undo:
        assert cu.unsaved_by(opened["ctx"]) == frozenset()


def test_a_saved_copy_clears_nothing(opened):
    _bus(opened["a"], "x")
    r = opened["a"].post("/api/projects/Copy")
    assert r.status_code == 200, r.text
    assert opened["a_id"] in cu.unsaved_by(opened["ctx"])


def test_a_save_that_moves_the_project_to_its_new_folder_clears_the_users(opened):
    _bus(opened["a"], "x")
    r = opened["a"].post("/api/projects/Moved", params={"rebind": True})
    assert r.status_code == 200, r.text
    [held] = [c for c in PyPSAService._contexts.values() if c.loaded_project == "Moved"]
    assert cu.unsaved_by(held) == frozenset()


@pytest.mark.parametrize("left_out", ["series", "settings"])
def test_a_save_that_leaves_something_out_clears_nothing(opened, left_out):
    from routers.projects import _save_context

    _bus(opened["a"], "x")
    config = opened["ctx"].solver_state["solver_config"]
    _save_context(
        opened["ctx"],
        "P1",
        storage_dir=opened["shared"]["P1_dir"],
        **(
            {"persist_user_ts": False}
            if left_out == "series"
            else {"solver_config_override": config}
        ),
    )
    assert opened["a_id"] in cu.unsaved_by(opened["ctx"])


def test_an_edit_that_lands_during_a_save_stays_recorded(opened, monkeypatch):
    from routers import projects

    _bus(opened["a"], "x")
    write = projects._write_meta

    def then_edit(*args, **kwargs):
        write(*args, **kwargs)
        dirty_state.bump_revision(opened["ctx"])

    monkeypatch.setattr(projects, "_write_meta", then_edit)
    projects._save_context(opened["ctx"], "P1", storage_dir=opened["shared"]["P1_dir"])
    assert opened["a_id"] in cu.unsaved_by(opened["ctx"])


def test_an_undo_carries_the_users(opened):
    _bus(opened["a"], "x")
    assert opened["a"].post("/api/network/undo").status_code == 200
    now = _ctx(opened["shared"])
    assert now is not opened["ctx"]
    assert cu.unsaved_by(now) == {opened["a_id"]}


def test_a_solver_setting_names_its_user(opened):
    config = opened["a"].get("/api/simulation/solver_config").json()
    config["solver_threads"] = 3
    r = opened["a"].put("/api/simulation/solver_config", json=config)
    assert r.status_code == 200, r.text
    assert cu.unsaved_by(opened["ctx"]) == {opened["a_id"]}


@pytest.mark.parametrize("how", ["load", "activate"])
def test_each_way_to_open_a_project_starts_with_nobody(opened, how):
    _open(opened["a"], opened["shared"]["P2"], how)
    assert cu.unsaved_by(_ctx(opened["shared"], "P2")) == frozenset()


@pytest.mark.parametrize("how", ["import", "template"])
def test_a_created_project_starts_with_nobody(opened, how):
    if how == "import":
        _bus(opened["a"], "x")
        assert (
            opened["a"].post("/api/projects/P1").status_code == 200
        )  # an edited, saved one
        data = opened["a"].get("/api/projects/P1/bundle").content
        r = opened["a"].post(
            "/api/projects/import_bundle?name=Imported",
            files={"file": ("p.pypsaproj.zip", data, "application/zip")},
        )
    else:
        r = opened["a"].post(
            "/api/projects/from_template/eh_microgrid", params={"name": "Imported"}
        )
    assert r.status_code in (200, 201), r.text
    [held] = [
        c for c in PyPSAService._contexts.values() if c.loaded_project == "Imported"
    ]
    assert cu.unsaved_by(held) == frozenset()


def test_a_solve_that_outlives_its_request_is_unknown(opened, monkeypatch):
    answered, marked = threading.Event(), threading.Event()
    ctx = opened["ctx"]
    ctx.network.add("Generator", "g", bus="P1_bus", p_nom=10, marginal_cost=1)
    ctx.network.add("Load", "l", bus="P1_bus", p_set=1)
    cu.agreed(ctx)
    mark = dirty_state.mark_dirty

    def later(*args):
        answered.wait(30)
        mark(*args)
        marked.set()

    monkeypatch.setattr(dirty_state, "mark_dirty", later)
    r = opened["a"].post("/api/simulation/run")
    assert r.status_code in (200, 202), r.text
    answered.set()
    assert marked.wait(60), ctx.solver_state.get("last_failure")
    assert cu.UNKNOWN in cu.unsaved_by(ctx)


def test_the_users_are_in_no_answer_and_no_file(opened):
    _bus(opened["a"], "x")
    texts = [
        opened["a"].get(p).text
        for p in ("/api/network/undo/info", "/api/projects", "/api/simulation/status")
    ]
    opened["ctx"].edits.users.add("mark-of-this-test")
    opened["a"].post("/api/projects/Copy")
    folder = opened["shared"]["P1_dir"].parent
    files = [p.read_bytes() for p in folder.rglob("*") if p.is_file()]
    assert not any("mark-of-this-test" in t for t in texts)
    assert files and not any(b"mark-of-this-test" in f for f in files)


# ── Notes of use ──────────────────────────────────────────────────────────────


def test_a_change_notes_the_open_project_and_the_named_one(opened, monkeypatch):
    from routers import projects

    seen = {}
    real = projects._save_context

    def look(ctx, *args, **kwargs):
        seen["open"] = cu.in_use(opened["ctx"])
        seen["named"] = cu.in_use(key=opened["ctx"].registry_key)
        seen["others"] = cu.in_use(
            opened["ctx"], key=opened["ctx"].registry_key, but=cu.current()
        )
        return real(ctx, *args, **kwargs)

    monkeypatch.setattr(projects, "_save_context", look)
    assert (
        opened["a"].post("/api/projects/P1", params={"expect": "P1"}).status_code == 200
    )
    assert seen == {"open": True, "named": True, "others": False}


def test_a_path_addressed_change_notes_a_project_that_is_not_open(opened, monkeypatch):
    from routers import projects

    key = _key(opened, "P2")
    seen = []
    real = projects._read_meta
    monkeypatch.setattr(
        projects, "_read_meta", lambda *a: seen.append(cu.in_use(key=key)) or real(*a)
    )
    opened["a"].patch(f"/api/projects/{opened['shared']['P2']}/settings", json={})
    opened["a"].patch(
        f"/api/projects/{opened['shared']['P2']}/scenario",
        json={"scenario_description": "d"},
    )
    assert any(seen)
    assert not cu.in_use(key=key)


def _key(opened, name):
    org = opened["ctx"].registry_key.split(":")[0]
    return f"{org}:{opened['shared'][name]}"


def test_a_failed_change_leaves_no_note(opened):
    assert (
        opened["a"]
        .put("/api/network/buses/nowhere", json={"name": "nowhere"})
        .status_code
        >= 400
    )
    assert not cu.in_use(opened["ctx"])


# ── The refusal ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "method, path, body",
    [
        ("post", "/api/network/buses", {"name": "late", "v_nom": 1}),
        ("post", "/api/network/undo", None),
        ("put", "/api/simulation/solver_config", {}),
        ("post", "/api/simulation/run", None),
        ("post", "/api/projects/P1", None),
        ("post", "/api/projects/Copy", None),
        ("post", "/api/projects/{id}/lock/heartbeat", None),
        ("post", "/api/chat/stream", {"session_id": "s", "message": "hi"}),
        ("delete", "/api/route-of-tomorrow", None),
    ],
)
def test_a_change_to_a_replaced_project_is_refused(
    opened, monkeypatch, method, path, body
):
    """Refused by default, also for a route that is not known yet."""
    held = opened["ctx"]
    _retire(held, slot=False)
    buses = set(held.network.buses.index)
    path = path.replace("{id}", opened["shared"]["P1"])
    kwargs = {"json": body} if body is not None else {}
    assert (
        _kind(getattr(opened["b"], method)(path, **kwargs))
        == "project_context_replaced"
    )
    assert set(held.network.buses.index) == buses
    assert len(held.undo.stack) == 0


def test_an_upload_to_a_replaced_project_is_refused(opened):
    _retire(opened["ctx"], slot=False)
    r = opened["b"].post(
        f"/api/projects/{opened['shared']['P1']}/uploads",
        files={"file": ("a.csv", b"a,b\n1,2\n", "text/csv")},
    )
    assert _kind(r) == "project_context_replaced"


def test_reading_a_replaced_project_still_answers(opened):
    _retire(opened["ctx"], slot=False)
    assert opened["b"].get("/api/network/buses").status_code == 200


@pytest.mark.parametrize("is_async", [False, True])
def test_a_change_that_ends_after_the_mark_is_refused(opened, is_async):
    """A sync handler runs in a thread, an async one in the request's task."""
    import main

    ctx = opened["ctx"]

    def handler():
        _retire(ctx)
        dirty_state.bump_revision(ctx)
        return {"ok": True}

    async def async_handler():
        return handler()

    main.app.post("/api/network/_probe")(async_handler if is_async else handler)
    try:
        assert (
            _kind(opened["b"].post("/api/network/_probe")) == "project_context_replaced"
        )
    finally:
        main.app.router.routes.pop()


@pytest.mark.parametrize("is_async", [False, True])
def test_a_change_to_another_replaced_project_is_refused(opened, is_async):
    """The handler changed a context the session has not open."""
    import main

    from services.project_context import ProjectContext

    other = ProjectContext(network=opened["ctx"].network.copy())
    _retire(other, slot=False)

    def handler():
        dirty_state.bump_inputs(other)
        return {"ok": True}

    async def async_handler():
        return handler()

    main.app.post("/api/network/_probe")(async_handler if is_async else handler)
    try:
        assert (
            _kind(opened["b"].post("/api/network/_probe")) == "project_context_replaced"
        )
    finally:
        main.app.router.routes.pop()


def _on_another_project(opened):
    """A opens P2; P1 stays in memory and is marked."""
    assert (
        opened["a"].post(f"/api/projects/{opened['shared']['P2']}/activate").status_code
        == 200
    )
    _retire(opened["ctx"], slot=False)


def test_a_site_location_of_a_replaced_project_is_not_written(opened):
    _on_another_project(opened)
    url = "/api/projects/P1/site-anchor"
    before = opened["a"].get(url).json()
    r = opened["a"].put(
        url,
        json={
            "anchor": {"lat": 53.5, "lng": 10.0, "source": "manual", "confirmed": True},
            "expected_revision": before["revision"],
        },
    )
    assert (
        r.status_code == 409
        and r.json()["detail"]["error_kind"] == "project_context_replaced"
    )
    assert opened["a"].get(url).json() == before


def test_a_data_centre_load_of_a_replaced_project_is_not_written(opened):
    _on_another_project(opened)
    r = opened["a"].put(
        "/api/campus-electrical/P1/dc-load", json={"site_latitude": 53.5}
    )
    assert (
        r.status_code == 409
        and r.json()["detail"]["error_kind"] == "project_context_replaced"
    )


def test_a_refused_part_ends_the_whole_request_with_the_refusal(opened):
    """The handler goes on without the refused part."""
    import contextlib

    import main

    from fastapi import HTTPException

    from services.project_context import ProjectContext

    other = ProjectContext(network=opened["ctx"].network.copy())
    _retire(other, slot=False)

    def handler():
        with contextlib.suppress(HTTPException):
            cu.refuse_replaced(other)
        return {"ok": True}

    main.app.post("/api/network/_probe")(handler)
    try:
        assert (
            _kind(opened["b"].post("/api/network/_probe")) == "project_context_replaced"
        )
    finally:
        main.app.router.routes.pop()


def test_the_request_that_sets_the_mark_itself_succeeds(opened):
    import main

    ctx = opened["ctx"]

    def handler():
        ctx.retired_by = cu.current()
        dirty_state.bump_revision(ctx)
        return {"ok": True}

    main.app.post("/api/network/_probe")(handler)
    try:
        assert opened["b"].post("/api/network/_probe").status_code == 200
    finally:
        main.app.router.routes.pop()


def test_an_error_of_the_handler_stays_its_own(opened):
    import main
    from fastapi import HTTPException

    def handler():
        _retire(opened["ctx"])
        raise HTTPException(400, "own")

    main.app.post("/api/network/_probe")(handler)
    try:
        assert opened["b"].post("/api/network/_probe").status_code == 400
    finally:
        main.app.router.routes.pop()


# ── The ways out ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("method, path", sorted(cu.WAYS_OUT))
def test_every_way_out_reaches_its_own_handler(opened, method, path):
    import main
    from services.project_write_gate import RULES

    _retire(opened["ctx"], slot=False)
    assert (method, path) in RULES
    url = (
        path.replace("{project_id}", opened["shared"]["P2"])
        .replace("{session_id}", "s")
        .replace("{template_id}", "none")
    )
    r = opened["b"].request(method, url)
    assert "project_context_replaced" not in r.text
    assert main.app is not None


@pytest.mark.parametrize("method, path", sorted(cu.WAYS_OUT))
def test_a_way_out_succeeds_whatever_a_part_of_it_reports(opened, method, path):
    import main
    from fastapi import HTTPException
    from fastapi.routing import APIRoute

    ctx, asked = opened["ctx"], []
    _retire(ctx, slot=False)

    def handler():
        try:
            cu.refuse_replaced(ctx)
        except HTTPException:
            asked.append(cu.current().reported)
        dirty_state.bump_revision(ctx)
        return {"ok": True}

    main.app.router.routes.insert(0, APIRoute(path, handler, methods=[method]))
    try:
        url = path.replace("{", "").replace("}", "")
        assert opened["b"].request(method, url).json() == {"ok": True}
    finally:
        main.app.router.routes.pop(0)
    assert asked == [True]


def _leave(opened, how):
    http, shared = opened["b"], opened["shared"]
    if how == "import":
        data = opened["a"].get("/api/projects/P2/bundle").content
        return http.post(
            "/api/projects/import_bundle?name=Imported",
            files={"file": ("p.pypsaproj.zip", data, "application/zip")},
        )
    if how == "password":
        from db.models import User
        from services.auth_service import hash_password

        with shared["session_local"]() as db:
            db.get(User, shared["editor"]).password_hash = hash_password(
                "old-pass-1234"
            )
            db.commit()
        return http.post(
            "/api/auth/change-password",
            json={
                "current_password": "old-pass-1234",
                "new_password": "new-pass-5678",
            },
        )
    method, path = {
        "open": ("POST", f"/api/projects/{shared['P2']}/activate"),
        "new": ("POST", "/api/network/reset"),
        "template": ("POST", "/api/projects/from_template/eh_microgrid?name=New"),
        "sign out": ("POST", "/api/auth/logout"),
        "lock": ("DELETE", f"/api/projects/{shared['P1']}/lock"),
        "stop": ("POST", "/api/chat/s/abort"),
    }[how]
    return http.request(method, path)


@pytest.mark.parametrize(
    "how",
    ["open", "new", "template", "import", "sign out", "lock", "password", "stop"],
)
def test_a_user_can_leave_a_replaced_project(opened, monkeypatch, how):
    from services import chat_service

    session = chat_service.ChatSession(owner_user_id=opened["b_id"])
    monkeypatch.setitem(chat_service._SESSIONS, "s", session)
    _retire(opened["ctx"], slot=False)
    r = _leave(opened, how)
    assert r.status_code in (200, 201, 204), r.text
    assert session.abort_event.is_set() is (how == "stop")


def test_a_stream_that_has_begun_runs_to_its_end(opened):
    """The mark comes while the answer is on its way."""
    import main
    from fastapi.responses import StreamingResponse

    ctx = opened["ctx"]

    def handler():
        def parts():
            yield b"one "
            _retire(ctx)
            dirty_state.bump_revision(ctx)
            yield b"two"

        return StreamingResponse(parts(), media_type="text/plain")

    main.app.post("/api/network/_probe")(handler)
    try:
        r = opened["b"].post("/api/network/_probe")
    finally:
        main.app.router.routes.pop()
    assert (r.status_code, r.text) == (200, "one two")


def test_a_stream_that_has_not_begun_is_a_whole_refusal(opened):
    import main
    from fastapi.responses import StreamingResponse

    def handler():
        _retire(opened["ctx"])
        return StreamingResponse(
            iter([b"one ", b"two"]), headers={"content-length": "7"}
        )

    main.app.post("/api/network/_probe")(handler)
    try:
        r = opened["b"].post("/api/network/_probe")
    finally:
        main.app.router.routes.pop()
    assert _kind(r) == "project_context_replaced"
    assert int(r.headers["content-length"]) == len(r.content)


@pytest.mark.parametrize(
    "method, path, out",
    [
        ("POST", "/api/projects/x/activate", True),
        ("POST", "/api/projects/x/activate/", True),
        ("POST", "/api/projects//activate", False),
        ("GET", "/api/projects/x/activate", False),
        ("POST", "/api/projects/x/activate/more", False),
        ("POST", "/api/projects/x", False),
    ],
)
def test_a_way_out_is_matched_whole(method, path, out):
    assert cu.is_way_out(method, path) is out


@pytest.mark.parametrize("how", ["load", "activate"])
def test_after_the_refusal_a_reload_leads_to_a_successful_edit(opened, how):
    http = opened["b"]
    _retire(opened["ctx"], slot=False)
    assert _kind(_bus(http, "late")) == "project_context_replaced"
    with PyPSAService._registry_lock:  # as the Save As leaves the registry
        PyPSAService._contexts.pop(opened["ctx"].registry_key)
    _open(http, opened["shared"]["P1"], how)
    assert _bus(http, "again").status_code == 201
    names = {b["name"] for b in http.get("/api/network/buses").json()}
    assert "again" in names and "late" not in names


def test_a_solve_job_does_not_start_on_a_replaced_context(opened):
    import uuid

    from services import solve_queue as sq

    ctx = opened["ctx"]
    _retire(ctx, slot=False)
    job = sq.SolveJob(
        id=uuid.uuid4(),
        project_id="P1",
        project_key=ctx.registry_key,
        storage_dir=str(opened["shared"]["P1_dir"]),
    )
    sq.solve_queue._run_job(job)
    assert job.status == "failed"
    assert "project_context_replaced" in str(job.error)
    assert ctx.solver_state.get("status") != "running"
