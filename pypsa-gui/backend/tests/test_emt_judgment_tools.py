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
