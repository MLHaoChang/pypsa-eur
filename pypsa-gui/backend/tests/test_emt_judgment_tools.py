"""
GC-30b: the two chat tools over the EMT pack judgment routes. Each calls its
route's handler in-process, so the route's lock check and 404 are the tool's.
"""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from db.models import User
from harness import catalogue
from services import campus_judgment, chat_tools, project_registry

P = {"project_id": "Chat Hub"}
TOOLS = {"campus_get_emt_judgment": "read", "campus_rejudge_emt_pack": "write"}


@pytest.fixture
def hub(_auth_db, seeded_identity):
    _engine, session_local = _auth_db
    with session_local() as db:
        user = db.get(User, seeded_identity["user_id"])
        yield project_registry.create_root(db, user, "Chat Hub")


def _spy(monkeypatch):
    calls: list = []
    monkeypatch.setattr(
        campus_judgment,
        "get_judgment",
        lambda project: (
            calls.append(("get_judgment", project.name))
            or {"cases": [], "stale": False}
        ),
    )
    monkeypatch.setattr(
        campus_judgment,
        "judge",
        lambda project, bundle: (
            calls.append(("judge", project.name, bundle)) or {"judged": bundle}
        ),
    )
    return calls


def test_registered_with_the_routes_and_tiers():
    for name, tier in TOOLS.items():
        assert (
            name in chat_tools.DISPATCHERS and catalogue.safety_tier_for(name) == tier
        )
        assert not catalogue.tool_edits_network(name)
    assert catalogue.TOOL_ROUTES["campus_get_emt_judgment"] == [
        ("GET", "/api/campus-electrical/{name}/judgment")
    ]
    assert catalogue.TOOL_ROUTES["campus_rejudge_emt_pack"] == [
        ("POST", "/api/campus-electrical/{name}/psse/{bundle}/emt/judge")
    ]


def test_get_reads_the_stored_judgment_through_the_route(hub, monkeypatch):
    from routers import projects

    monkeypatch.setattr(
        projects, "_check_project_lock", lambda *a: pytest.fail("a read checks no lock")
    )
    calls = _spy(monkeypatch)
    assert chat_tools.DISPATCHERS["campus_get_emt_judgment"](**P) == {
        "cases": [],
        "stale": False,
    }
    assert calls == [("get_judgment", "Chat Hub")]


def test_rejudge_runs_the_judge_on_the_named_bundle(hub, monkeypatch):
    calls = _spy(monkeypatch)
    out = chat_tools.DISPATCHERS["campus_rejudge_emt_pack"](**P, bundle="b1")
    assert out == {"judged": "b1"} and calls == [("judge", "Chat Hub", "b1")]


def test_rejudge_refuses_under_the_projects_lock_before_judging(hub, monkeypatch):
    from routers import projects

    def refuse(db, target, user):
        raise HTTPException(status_code=409, detail="locked by someone else")

    monkeypatch.setattr(projects, "_check_project_lock", refuse)
    calls = _spy(monkeypatch)
    with pytest.raises(HTTPException) as exc:
        chat_tools.DISPATCHERS["campus_rejudge_emt_pack"](**P, bundle="b1")
    assert exc.value.status_code == 409 and calls == []


@pytest.mark.parametrize(
    "tool, args",
    [("campus_get_emt_judgment", {}), ("campus_rejudge_emt_pack", {"bundle": "b1"})],
)
def test_a_non_member_gets_the_routes_404(
    hub, second_identity, monkeypatch, tool, args
):
    calls = _spy(monkeypatch)
    chat_tools.set_acting_user(second_identity["user_id"])
    with pytest.raises(HTTPException) as exc:
        chat_tools.DISPATCHERS[tool](**P, **args)
    assert exc.value.status_code == 404 and calls == []


# ── the loop path: viewer role and error kinds (GK B, #2363) ─────────────────


def _dispatch(name: str, args: dict) -> list:
    from harness.loop import dispatch_tool_call
    from harness.session import ChatSession

    return list(
        dispatch_tool_call(
            ChatSession(model="m"),
            {"id": "t1", "name": name, "input": {**P, **args}},
            [],
        )
    )


def _error(frames: list) -> dict:
    errors = [d for e, d in frames if e == "tool_error"]
    assert errors, frames
    return errors[0]


def test_a_viewer_cannot_rejudge_through_chat_and_can_still_read(
    hub, _auth_db, seeded_identity, monkeypatch
):
    from services.project_write_gate import KIND
    from tests.test_viewer_role_gate import _grant, _member

    _engine, session_local = _auth_db
    viewer = _member(session_local, seeded_identity["org_id"])
    _grant(session_local, hub.id, viewer, "view", by=seeded_identity["user_id"])
    calls = _spy(monkeypatch)
    chat_tools.set_acting_user(viewer)
    err = _error(_dispatch("campus_rejudge_emt_pack", {"bundle": "b1"}))
    assert err.get("error_kind") == KIND and calls == []
    frames = _dispatch("campus_get_emt_judgment", {})
    assert not [1 for e, _ in frames if e == "tool_error"] and calls == [
        ("get_judgment", "Chat Hub")
    ]


def test_the_older_campus_write_tools_refuse_a_viewer_too(
    hub, _auth_db, seeded_identity, monkeypatch
):
    from services import campus_electrical_service as ce
    from services.project_write_gate import KIND
    from tests.test_viewer_role_gate import _grant, _member

    _engine, session_local = _auth_db
    viewer = _member(session_local, seeded_identity["org_id"])
    _grant(session_local, hub.id, viewer, "view", by=seeded_identity["user_id"])
    monkeypatch.setattr(
        ce,
        "cancel_milp_job",
        lambda *a, **k: pytest.fail("a viewer's write reached the service"),
    )
    chat_tools.set_acting_user(viewer)
    assert _error(_dispatch("campus_cancel_milp", {})).get("error_kind") == KIND


@pytest.mark.parametrize(
    "tool, args, service, status, kind",
    [
        (
            "campus_get_emt_judgment",
            {},
            "get_judgment",
            409,
            "campus_judgment_unreadable",
        ),
        (
            "campus_rejudge_emt_pack",
            {"bundle": "b"},
            "judge",
            404,
            "campus_bundle_not_found",
        ),
        (
            "campus_rejudge_emt_pack",
            {"bundle": "b"},
            "judge",
            404,
            "campus_pack_not_found",
        ),
        (
            "campus_rejudge_emt_pack",
            {"bundle": "b"},
            "judge",
            409,
            "campus_judgment_no_profile",
        ),
        (
            "campus_rejudge_emt_pack",
            {"bundle": "b"},
            "judge",
            409,
            "campus_judgment_profile_changed",
        ),
        (
            "campus_rejudge_emt_pack",
            {"bundle": "b"},
            "judge",
            503,
            "campus_judgment_unavailable",
        ),
        (
            "campus_rejudge_emt_pack",
            {"bundle": "b"},
            "judge",
            409,
            "campus_run_in_progress",
        ),
        (
            "campus_rejudge_emt_pack",
            {"bundle": "b"},
            "judge",
            409,
            "campus_pack_results_link",
        ),
        (
            "campus_rejudge_emt_pack",
            {"bundle": "b"},
            "judge",
            422,
            "campus_run_unreadable",
        ),
    ],
)
def test_each_refusal_reaches_the_model_with_a_manifest_kind(
    hub, monkeypatch, tool, args, service, status, kind
):
    from smoke.json_fragments import tool_error_kinds

    def refuse(*a, **k):
        raise campus_judgment._refuse(status, kind, "refused")

    monkeypatch.setattr(campus_judgment, service, refuse)
    got = _error(_dispatch(tool, args)).get("error_kind")
    assert got == kind and got in tool_error_kinds()


def test_a_project_of_another_kind_is_refused_with_a_manifest_kind(hub, monkeypatch):
    from services import campus_electrical_service as ce
    from smoke.json_fragments import tool_error_kinds

    monkeypatch.setattr(ce, "kind_of", lambda project: "dispatch")
    monkeypatch.setattr(ce, "require_engine", lambda: None)
    for tool, args in (
        ("campus_get_emt_judgment", {}),
        ("campus_rejudge_emt_pack", {"bundle": "b"}),
    ):
        got = _error(_dispatch(tool, args)).get("error_kind")
        assert got == "campus_wrong_project_kind" and got in tool_error_kinds(), tool


def test_a_handler_the_routers_do_not_serve_counts_as_a_write(
    hub, _auth_db, seeded_identity
):
    from services.project_write_gate import KIND
    from tests.test_viewer_role_gate import _grant, _member

    def stray(proj, db):  # on neither router
        pytest.fail("a viewer reached an unplaced handler")

    _engine, session_local = _auth_db
    viewer = _member(session_local, seeded_identity["org_id"])
    _grant(session_local, hub.id, viewer, "view", by=seeded_identity["user_id"])
    chat_tools.set_acting_user(viewer)
    assert chat_tools._campus_route_writes(stray)
    with pytest.raises(HTTPException) as exc:
        chat_tools._campus_route(stray, "Chat Hub")
    assert exc.value.detail["error_kind"] == KIND


def test_every_handler_the_campus_dispatchers_pass_resolves_to_a_route():
    """Each `from routers.campus_electrical|gridspine import <handler> as _h` the dispatchers
    hand to `_campus_route` serves a route, so its method set is never empty."""
    import ast
    from importlib import import_module
    from pathlib import Path

    root = Path(chat_tools.__file__).parent
    files = [
        root / "chat_tools.py",
        *sorted((root / "chat_dispatchers").glob("[!_]*.py")),
    ]
    seen = 0
    for path in files:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (
                isinstance(node, ast.ImportFrom)
                and node.module in ("routers.campus_electrical", "routers.gridspine")
            ):
                continue
            for alias in node.names:
                if alias.asname != "_h":
                    continue
                handler = getattr(import_module(node.module), alias.name)
                assert chat_tools._campus_route_methods(handler), (
                    path.name,
                    alias.name,
                )
                seen += 1
    assert seen > 20
