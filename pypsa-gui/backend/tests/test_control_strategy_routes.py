# ruff: noqa: F811
"""DC 12 slice 12b: the control-strategy routes and chat tools are gated (GK B P4).
Each guard test first shows the call succeeding unguarded, then refused with nothing applied."""

from __future__ import annotations

from types import SimpleNamespace

import threading

import pytest
from fastapi import HTTPException

from db.models import Project
from services import control_strategy as cst
from services.chat_dispatchers import campus_control_strategy as dispatch


class _CountingLock:
    """A lock that records each acquire, so a test sees one hold across both calls (two
    ``with`` blocks would show two acquires and an unheld gap)."""

    def __init__(self):
        self.lock, self.acquires, self.events = threading.Lock(), 0, []

    def __enter__(self):
        self.lock.acquire()
        self.acquires += 1
        self.events.append(("acquire", self.acquires))
        return self

    def __exit__(self, *exc):
        self.events.append(("release", self.acquires))
        self.lock.release()

    def locked(self):
        return self.lock.locked()

    def mark(self, what):
        self.events.append((what, self.acquires))


from tests.test_campus_island_service import hub as router_hub  # noqa: F401
from tests.test_worksheet_foreign_lock import _is_lock_refusal, same_org_other_user  # noqa: F401

_BASE = "/api/campus-electrical/Router Hub/island/control-strategy"


def test_the_read_route_returns_the_proposal(client, router_hub, monkeypatch):  # noqa: F811
    monkeypatch.setattr(
        cst, "proposal", lambda project: {"state": "ready", "project": project.name}
    )
    resp = client.get(_BASE)
    assert resp.status_code == 200 and resp.json() == {
        "state": "ready",
        "project": "Router Hub",
    }


def test_the_apply_route_checks_the_card_then_applies(client, router_hub, monkeypatch):  # noqa: F811
    from harness import edit_card

    calls, checked, held = [], [], []
    lock = _CountingLock()
    monkeypatch.setattr(cst, "apply_lock", lambda project: lock)
    monkeypatch.setattr(edit_card, "preview", lambda *a, **kw: {"rows": []})
    monkeypatch.setattr(
        edit_card,
        "require_current",
        lambda tool, args, card: (
            checked.append((tool, card["digest"]))
            or held.append(lock.locked())
            or lock.mark("check")
        ),
    )
    monkeypatch.setattr(
        edit_card, "receipt", lambda card, args: {"outcome": "verified"}
    )
    monkeypatch.setattr(
        cst,
        "apply",
        lambda project: (
            calls.append(project)
            or held.append(lock.locked())
            or lock.mark("apply")
            or {"changes": [], "ledger": ["l"]}
        ),
    )
    resp = client.post(f"{_BASE}/apply", json={"digest": "d1"})
    assert held == [True, True] and not lock.locked()  # 12b-3: held from check to write
    # one hold from the check to the write: a single acquire, both calls inside it
    assert lock.events == [("acquire", 1), ("check", 1), ("apply", 1), ("release", 1)]
    assert resp.status_code == 200
    assert resp.json() == {
        "changes": [],
        "ledger": ["l"],
        "receipt": {"outcome": "verified"},
    }
    assert checked == [("campus_apply_control_strategy", "d1")]
    ((row,),) = [calls]
    assert isinstance(row, Project) and row.name == "Router Hub"


def test_the_apply_route_requires_a_digest(client, router_hub, monkeypatch):  # noqa: F811
    monkeypatch.setattr(cst, "apply", lambda *a, **kw: pytest.fail("not reached"))
    for kwargs in ({}, {"json": {}}, {"json": {"digest": None}}):
        assert client.post(f"{_BASE}/apply", **kwargs).status_code == 422


def test_apply_refuses_a_foreign_lock(
    client, router_hub, same_org_other_user, monkeypatch
):  # noqa: F811
    """Refused under another user's lock, open to the holder."""
    from harness import edit_card

    applied = []
    monkeypatch.setattr(edit_card, "preview", lambda *a, **kw: {"rows": []})
    monkeypatch.setattr(edit_card, "require_current", lambda *a, **kw: None)
    monkeypatch.setattr(edit_card, "receipt", lambda card, args: {})
    monkeypatch.setattr(
        cst, "apply", lambda project: applied.append(project.name) or {"changes": []}
    )
    assert client.post("/api/projects/Router Hub/lock").status_code == 200
    assert _is_lock_refusal(
        same_org_other_user.post(f"{_BASE}/apply", json={"digest": "d1"})
    )
    assert applied == []
    assert (
        client.post(f"{_BASE}/apply", json={"digest": "d1"}).status_code == 200
    )  # the holder
    assert applied == ["Router Hub"]


# ── the chat write tool ───────────────────────────────────────────────────────


@pytest.fixture
def seam(monkeypatch):
    """The dispatcher's chat seam, with the project resolution and gates recorded."""
    from contextlib import contextmanager

    from harness import edit_card
    from services import chat_tools, project_write_gate

    project, state = (
        SimpleNamespace(id=1, name="P"),
        {"lock": None, "view": None, "applied": [], "apply_lock": _CountingLock()},
    )

    @contextmanager
    def acting():
        yield "db", "user"

    def for_write(db, user, pid):
        if state["lock"]:
            raise HTTPException(409, {"error_kind": "project_locked"})
        return project

    def writable(db, user, p):
        assert p is project  # the project the tool names
        if state["view"]:
            raise HTTPException(403, {"error_kind": "project_view_only"})

    monkeypatch.setattr(chat_tools, "_acting", acting)
    monkeypatch.setattr(chat_tools, "_gridspine_project_for_write", for_write)
    monkeypatch.setattr(project_write_gate, "require_writable", writable)
    monkeypatch.setattr(edit_card, "approved_digest", lambda: None)
    monkeypatch.setattr(cst, "apply_lock", lambda p: state["apply_lock"])
    monkeypatch.setattr(
        cst, "apply", lambda p: state["applied"].append(p) or {"changes": ["c"]}
    )
    return state


@pytest.mark.parametrize("gate, code", [("lock", 409), ("view", 403)])
def test_the_chat_apply_runs_only_when_the_named_project_is_writable(seam, gate, code):
    assert dispatch.campus_apply_control_strategy("pid") == {
        "changes": ["c"]
    }  # unguarded: it applies
    seam[gate] = True
    with pytest.raises(HTTPException) as exc:
        dispatch.campus_apply_control_strategy("pid")
    assert exc.value.status_code == code and len(seam["applied"]) == 1


def test_the_chat_apply_checks_the_approved_card(seam, monkeypatch):
    from harness import edit_card

    checked, held = [], []
    lock = seam["apply_lock"]
    monkeypatch.setattr(edit_card, "approved_digest", lambda: "d9")
    monkeypatch.setattr(
        edit_card,
        "require_current",
        lambda tool, args, card: (
            checked.append((tool, args, card))
            or held.append(lock.locked())
            or lock.mark("check")
        ),
    )
    monkeypatch.setattr(
        cst,
        "apply",
        lambda p: (
            held.append(lock.locked()) or lock.mark("apply") or {"changes": ["c"]}
        ),
    )
    dispatch.campus_apply_control_strategy("pid")
    assert checked == [
        ("campus_apply_control_strategy", {"project_id": "pid"}, {"digest": "d9"})
    ]
    assert held == [True, True] and not lock.locked()  # 12b-3: held from check to write
    # one hold from the check to the write: a single acquire, both calls inside it
    assert lock.events == [("acquire", 1), ("check", 1), ("apply", 1), ("release", 1)]


def test_the_apply_tool_is_carded():
    from harness import edit_card

    assert edit_card.is_edit("campus_apply_control_strategy")
    assert "campus_apply_control_strategy" in edit_card.ADAPTERS
