"""GC-10: the compliance workflow tools, through the chat loop's dispatch.

Each tool serves one `/api/grid-compliance` route and answers as it does: a
read shows the tracker, a write passes the project's access rule, the edit lock
and the tracker's guards, and every refusal keeps its `error_kind`.
"""

from __future__ import annotations

import json

import pytest

from harness.catalogue_tools import grid_compliance as schemas
from services import chat_tools
from services.grid_compliance import catalogue as cat
from services.grid_compliance import store
from tests import test_viewer_role_gate as gate

as_user = gate.as_user
baseline = gate.baseline
helpers_state = gate.helpers_state
world = gate.world

WRITES = {
    "grid_compliance_set_status": {"code": "01", "status": "data"},
    "grid_compliance_set_data": {
        "code": "01",
        "items": [{"item_id": "single-line", "label": "Single-line diagram"}],
    },
    "grid_compliance_freeze": {"code": "01"},
    "grid_compliance_log_comment": {
        "code": "01",
        "date": "2026-11-01",
        "comment": "Cite the clause.",
    },
    "grid_compliance_answer_comment": {
        "code": "01",
        "comment_id": "C-001",
        "response": "Done.",
    },
    "grid_compliance_build_pack": {"code": "01"},
}


def _dispatch(world, user, tool, args):
    from harness.loop import dispatch_tool_call
    from harness.session import ChatSession
    from services.pypsa_service import PyPSAService

    binding = PyPSAService.bind_request_context(world["ctx"])
    chat_tools.set_acting_user(user)
    try:
        frames = list(
            dispatch_tool_call(
                ChatSession(), {"id": "gc", "name": tool, "input": args}, []
            )
        )
    finally:
        PyPSAService.reset_request_context(binding)
    errors = [d for e, d in frames if e == "tool_error"]
    results = [d for e, d in frames if e == "tool_result"]
    return errors, results


def _ok(world, tool, args, user=None):
    errors, results = _dispatch(world, user or world["editor"], tool, args)
    assert not errors, errors
    out = results[-1].get("result", results[-1])
    return json.loads(out) if isinstance(out, str) else out


def _kind(world, tool, args, user=None):
    errors, _ = _dispatch(world, user or world["editor"], tool, args)
    assert errors, "expected a refusal"
    return errors[0].get("error_kind")


def _row(world, code):
    return _ok(world, "grid_compliance_get", {"code": code})


def test_the_status_enum_is_the_catalogue_ladder():
    assert tuple(schemas.STATUS_ENUM) == cat.STATUSES


def test_every_route_of_the_section_is_served_by_one_tool():
    from tests.test_route_chat_disposition import SERVED_BY_TOOL

    served = {
        k: v
        for k, v in SERVED_BY_TOOL.items()
        if k[1].startswith("/api/grid-compliance")
    }
    assert len(served) == 7
    assert set(served.values()) == {t["name"] for t in schemas.TOOLS}


def test_each_write_tool_is_lock_gated_and_a_non_network_write():
    from services.chat_dispatchers import grid_compliance as D

    assert D.LOCK_GATED == set(WRITES) == schemas.NON_NETWORK_WRITES


def test_the_tracker_reads_back_what_the_writes_stored(world):
    start = _ok(world, "grid_compliance_get", {})
    assert len(start["deliverables"]) == 25
    assert set(start["deliverables"][0]) == {"code", "title", "status"}
    assert _ok(world, "grid_compliance_set_status", {"code": "01", "status": "data"})
    comment = _ok(
        world, "grid_compliance_log_comment", WRITES["grid_compliance_log_comment"]
    )
    cid = comment["comment_id"]
    assert (
        _ok(world, "grid_compliance_get", {})["deliverables"][0]["open_comments"] == 1
    )
    answered = _ok(
        world,
        "grid_compliance_answer_comment",
        {
            "code": "01",
            "comment_id": cid,
            "response": "Clause cited.",
            "status": "responded",
        },
    )
    assert answered["status"] == "responded"
    items = WRITES["grid_compliance_set_data"]
    _ok(world, "grid_compliance_set_data", items)
    row = _row(world, "01")
    assert row["status"] == "data"
    assert [i["item_id"] for i in row["data"]] == ["single-line"]
    assert [c["response"] for c in row["comments"]] == ["Clause cited."]
    assert (
        _ok(world, "grid_compliance_get", {})["deliverables"][0]["open_comments"] == 1
    )
    _ok(
        world,
        "grid_compliance_answer_comment",
        {"code": "01", "comment_id": cid, "status": "closed"},
    )
    assert (
        "open_comments" not in _ok(world, "grid_compliance_get", {})["deliverables"][0]
    )


def test_a_guard_of_the_tracker_refuses_with_its_error_kind(world):
    kind = _kind(
        world, "grid_compliance_set_status", {"code": "01", "status": "submitted"}
    )
    assert kind and kind.startswith("gc_")
    assert _row(world, "01")["status"] == "not_started"


def test_an_invalid_body_is_a_typed_422_and_stores_nothing(world):
    # A status off the ladder never leaves the schema guard; the rest reach the route's own check.
    assert (
        _kind(world, "grid_compliance_set_status", {"code": "01", "status": "bogus"})
        == "required_guard_failed"
    )
    bad = {"code": "01", "items": [{"item_id": "Bad Id", "label": "x"}]}
    assert _kind(world, "grid_compliance_set_data", bad) == "gc_invalid"
    assert (
        _kind(
            world,
            "grid_compliance_log_comment",
            {"code": "01", "date": "yesterday", "comment": "x"},
        )
        == "gc_invalid"
    )


def test_an_unknown_deliverable_is_refused_on_a_read_and_a_write(world):
    assert (
        _kind(world, "grid_compliance_get", {"code": "99"}) == "gc_unknown_deliverable"
    )
    assert _kind(world, "grid_compliance_set_status", {"code": "99", "status": "data"})


@pytest.mark.parametrize("tool", sorted(WRITES))
def test_a_write_is_refused_under_a_foreign_lock_and_changes_nothing(
    world, client, tool
):
    before = _ok(world, "grid_compliance_get", {})
    assert client.post(f"/api/projects/{world['project']}/lock").status_code == 200
    errors, _ = _dispatch(world, world["editor"], tool, WRITES[tool])
    assert errors, f"{tool} wrote under a lock another user holds"
    assert _ok(world, "grid_compliance_get", {}, user=world["editor"]) == before


@pytest.mark.parametrize("tool", sorted(WRITES))
def test_a_viewer_cannot_write(world, tool):
    errors, _ = _dispatch(world, world["viewer"], tool, WRITES[tool])
    assert errors


def test_a_viewer_can_read(world):
    assert _ok(world, "grid_compliance_get", {}, user=world["viewer"])["deliverables"]


def test_a_busy_tracker_lock_is_the_routes_typed_refusal(world, monkeypatch):
    from contextlib import contextmanager

    @contextmanager
    def busy(path, **kwargs):
        raise TimeoutError
        yield  # pragma: no cover

    monkeypatch.setattr(store, "file_lock", busy)
    assert (
        _kind(world, "grid_compliance_set_status", {"code": "01", "status": "data"})
        == "gc_tracker_busy"
    )
