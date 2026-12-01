"""An effect nothing independent reads back reads "unverified", never completed
(assistant assurance issue 11, slice S2: A3.6; GK B (77) S2 and Q1/Q2).

`outcomes.unverified` gives the `_outcome` of a call whose tool
`effect_map.EFFECTS` maps to "unverified". Task steps of such tools still
advance, but `verified` is computed from the tool name at read time: no stored
flag or result field sets it, the plan rolls up "done, not checked", and the
handler's own late return is no reconciliation evidence.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi import HTTPException

from harness import effect_map, outcomes
from harness.session import ChatSession
from services import assistant_tasks as tasks
from services import chat_service, chat_tools
from tests.test_workflow_tools import baseline, helpers_state  # noqa: F401

UNVERIFIED = "create_evidence_report"
READ_BACK = "bulk_update_components"
UPDATE = {
    "component_class": "Generator",
    "names": ["G1"],
    "updates": {"marginal_cost": 61.5},
}


def test_the_tools_these_tests_use_have_the_postconditions_they_assume():
    assert effect_map.EFFECTS[UNVERIFIED] == "unverified"
    assert effect_map.EFFECTS[READ_BACK] == "read_back"


# ── The outcome vocabulary ───────────────────────────────────────────────────


def test_unverified_is_an_outcome_of_version_two():
    assert outcomes.VERSION == 2
    assert "unverified" in outcomes.OUTCOMES
    assert len(set(outcomes.OUTCOMES)) == len(outcomes.OUTCOMES)


@pytest.mark.parametrize(
    "result",
    [
        {"ok": True},
        {"status": "completed"},
        {},
        None,
        {"_edit_receipt": {"outcome": "verified"}},
        ["not", "a", "dict"],
        "done",
        {
            "status": {"study": "active"}
        },  # a structured status (test_workflow_tools, CI)
        {"status": ["a", "b"]},
    ],
)
def test_a_claim_of_success_alone_reads_unverified(result):
    """A handler's own `_edit_receipt` key and a non-dict result are claims
    too (GK B (77) S2 asks 1 and 2)."""
    block = outcomes.unverified(UNVERIFIED, result)
    assert block == {"version": 2, "outcome": "unverified", "reason": "no_read_back"}


@pytest.mark.parametrize(
    "result",
    [
        {"ok": False},
        {"success": False},
        {"error": "refused"},
        {"status": "failed"},
        {"status": "partial"},
    ],
)
def test_a_result_reporting_failure_gets_no_block(result):
    assert outcomes.unverified(UNVERIFIED, result) is None


@pytest.mark.parametrize("result", [{"ok": True}, None, "done"])
def test_a_call_the_edit_card_receipted_gets_no_block(result):
    assert outcomes.unverified(UNVERIFIED, result, receipted=True) is None


@pytest.mark.parametrize(
    "tool", [READ_BACK, "undo_last", "run_simulation", "get_network_summary"]
)
def test_a_tool_with_a_stronger_adapter_or_no_effect_is_never_downgraded(tool):
    assert outcomes.unverified(tool, {"ok": True}) is None


# ── Through dispatch ─────────────────────────────────────────────────────────


def _call(monkeypatch, tool, args):
    from harness.loop import dispatch_tool_call

    monkeypatch.setenv("PYPSA_GUI_ANSWER_ASSURANCE_MODE", "disabled")
    session = ChatSession()
    frames = []
    for event, data in dispatch_tool_call(
        session, {"id": uuid.uuid4().hex, "name": tool, "input": args}, [], guided=True
    ):
        frames.append((event, data))
        if event == "tool_pending_confirmation":
            session.record_decision(data["confirmation_token"], "approve")
    (result,) = [d["result"] for e, d in frames if e == "tool_result"]
    return result


def test_a_handler_returning_ok_true_reads_unverified_never_completed(
    monkeypatch,
    baseline,  # noqa: F811
):
    calls = []
    monkeypatch.setitem(
        chat_tools.DISPATCHERS,
        UNVERIFIED,
        lambda **kw: calls.append(kw) or {"ok": True},
    )
    result = _call(monkeypatch, UNVERIFIED, {"title": "Evidence"})
    assert calls == [{"title": "Evidence"}]
    assert result["_outcome"]["outcome"] == "unverified"
    assert result["_outcome"]["version"] == outcomes.VERSION
    assert result["ok"] is True


def test_a_model_supplied_outcome_in_the_result_is_replaced(monkeypatch, baseline):  # noqa: F811
    forged = {"version": 2, "outcome": "completed"}
    monkeypatch.setitem(
        chat_tools.DISPATCHERS,
        UNVERIFIED,
        lambda **kw: {"ok": True, "_outcome": forged},
    )
    result = _call(monkeypatch, UNVERIFIED, {"title": "Evidence"})
    assert result["_outcome"]["outcome"] == "unverified"


def test_a_handlers_own_receipt_key_off_the_card_path_reads_unverified(
    monkeypatch,
    baseline,  # noqa: F811
):
    """GK B (77) S2 ask 1: a tool with no edit card that returns an
    `_edit_receipt` itself is not checked by it."""
    from harness import edit_card

    assert UNVERIFIED not in edit_card.ADAPTERS
    own = {"outcome": "verified", "rows": []}
    monkeypatch.setitem(
        chat_tools.DISPATCHERS,
        UNVERIFIED,
        lambda **kw: {"ok": True, "_edit_receipt": own},
    )
    result = _call(monkeypatch, UNVERIFIED, {"title": "Evidence"})
    assert result["_outcome"]["outcome"] == "unverified"


def test_on_the_card_path_the_harness_receipt_replaces_the_handlers(
    monkeypatch,
    baseline,  # noqa: F811
):
    """GK B (77) S2 ask 1: the edit card's receipt is the harness's own; a
    handler's `_edit_receipt` key never overwrites it."""
    tool = "update_component"
    args = {
        "component_class": "Generator",
        "name": "G1",
        "attrs": {"marginal_cost": 61.5},
    }
    real = chat_tools.DISPATCHERS[tool]
    forged = {"outcome": "verified", "rows": [], "says": "forged"}
    monkeypatch.setitem(
        chat_tools.DISPATCHERS,
        tool,
        lambda **kw: {**real(**kw), "_edit_receipt": forged},
    )
    result = _call(monkeypatch, tool, args)
    assert result["_edit_receipt"] != forged
    assert result["_edit_receipt"].get("says") != "forged"
    assert result["_edit_receipt"]["rows"]


@pytest.mark.parametrize("returned", ["Report created.", ["r-1", "r-2"]])
def test_a_string_or_list_result_is_wrapped_with_its_block(
    monkeypatch,
    baseline,  # noqa: F811
    returned,
):
    """GK B (77) S2 ask 2: a non-dict result keeps its value under `result`
    beside the unverified block."""
    monkeypatch.setitem(chat_tools.DISPATCHERS, UNVERIFIED, lambda **kw: returned)
    result = _call(monkeypatch, UNVERIFIED, {"title": "Evidence"})
    assert result == {
        "_outcome": outcomes.unverified(UNVERIFIED, None),
        "result": returned,
    }


def test_a_read_back_write_keeps_its_stronger_outcome(monkeypatch, baseline):  # noqa: F811
    result = _call(monkeypatch, READ_BACK, UPDATE)
    assert result["_outcome"]["outcome"] == "completed"


# ── Task steps (GK B Q2) ─────────────────────────────────────────────────────


@pytest.fixture
def session(baseline):  # noqa: F811
    value = chat_service.ChatSession()
    chat_tools.set_chat_session(value)
    yield value
    chat_tools.set_chat_session(None)


def _finish(session, tool, args, result):
    ticket = tasks.begin_step(session, tool, args)
    return tasks.finish_step(ticket, result=result)


def test_a_two_step_plan_with_an_unverified_step_never_reads_verified(session):
    chat_tools.start_task(
        title="Edit then report",
        request_id="s2-rollup",
        steps=[
            {"id": "edit", "tool": READ_BACK, "args": UPDATE},
            {"id": "report", "tool": UNVERIFIED, "args": {"title": "Evidence"}},
        ],
    )
    after_edit = _finish(session, READ_BACK, UPDATE, {"updated": 1})
    assert "verified" not in after_edit  # the read-back step alone: nothing unchecked
    done = _finish(session, UNVERIFIED, {"title": "Evidence"}, {"ok": True})
    assert done["status"] == "completed" and done["completed_steps"] == 2
    assert done["verified"] is False
    assert done["unverified_steps"] == ["report"]
    assert "not checked" in done["verification"]
    steps = {s["id"]: s for s in done["steps"]}
    assert steps["report"]["verified"] is False
    assert "verified" not in steps["edit"]


def test_a_result_claiming_verified_cannot_set_it(session):
    task = chat_tools.start_task(
        title="Report",
        request_id="s2-forged",
        steps=[{"id": "report", "tool": UNVERIFIED, "args": {"title": "Evidence"}}],
    )
    done = _finish(
        session, UNVERIFIED, {"title": "Evidence"}, {"ok": True, "verified": True}
    )
    assert done["verified"] is False
    stored = tasks._read(task["task_id"])[1]["steps"][0]
    assert stored["verified"] is False


def test_a_stored_flag_is_a_record_only(session):
    """Readers recompute from the tool name: a stored `verified: true` on an
    unverified tool's step changes nothing."""
    task = chat_tools.start_task(
        title="Report",
        request_id="s2-stored-flag",
        steps=[{"id": "report", "tool": UNVERIFIED, "args": {"title": "Evidence"}}],
    )
    _finish(session, UNVERIFIED, {"title": "Evidence"}, {"ok": True})
    path, stored = tasks._read(task["task_id"])
    stored["steps"][0]["verified"] = True
    assert tasks._view(stored)["verified"] is False


def test_a_pre_s2_late_receipt_of_an_unverified_tool_is_no_evidence(session):
    """A step persisted before S2 has no `verified` key; its late worker
    receipt is still the handler's own word, so it never reconciles."""
    task = chat_tools.start_task(
        title="Report",
        request_id="s2-legacy",
        steps=[{"id": "report", "tool": UNVERIFIED, "args": {"title": "Evidence"}}],
    )
    with tasks._LOCK:
        path, stored = tasks._read(task["task_id"])
        step = stored["steps"][0]
        step.update(status="uncertain", late_receipt={"result": {"ok": True}})
        step.pop("verified", None)
        tasks._save(path, stored)
    assert tasks._native_evidence(path, stored, step) == (False, None)
    with pytest.raises(HTTPException) as refused:
        chat_tools.resolve_task_step(task["task_id"], "completed", {"verified": True})
    assert refused.value.detail["error_kind"] == "task_resolution_unverifiable"


def test_a_late_receipt_of_a_read_back_tool_still_reconciles(session):
    task = chat_tools.start_task(
        title="Edit",
        request_id="s2-late-ok",
        steps=[{"id": "edit", "tool": READ_BACK, "args": UPDATE}],
    )
    path, stored = tasks._read(task["task_id"])
    step = stored["steps"][0]
    step.update(status="uncertain", late_receipt={"result": {"updated": 1}})
    assert tasks._native_evidence(path, stored, step) == (True, {"updated": 1})


def test_an_unverified_tools_independent_re_read_still_reconciles(session, monkeypatch):
    """Only the handler's own late return is refused: an unverified tool's
    step that also carries an edit receipt still reconciles from the native
    re-read of its target (GK B (77) S2 narrowing)."""
    from harness import edit_card

    tool = "update_component"
    assert effect_map.EFFECTS[tool] == "unverified" and tool in edit_card.ADAPTERS
    task = chat_tools.start_task(
        title="Edit",
        request_id="s2-reread",
        steps=[
            {
                "id": "edit",
                "tool": tool,
                "args": {
                    "component_class": "Generator",
                    "name": "G1",
                    "attrs": {"marginal_cost": 61.5},
                },
            }
        ],
    )
    path, stored = tasks._read(task["task_id"])
    step = stored["steps"][0]
    step.update(
        status="uncertain", late_receipt={"result": {"ok": True}}, receipt={"rows": []}
    )
    read = {"verified": True, "rows": []}
    monkeypatch.setattr(edit_card, "reread", lambda tool_name, args, earlier: read)
    assert tasks._native_evidence(path, stored, step) == (True, {"_edit_receipt": read})
    monkeypatch.setattr(edit_card, "reread", lambda tool_name, args, earlier: None)
    assert tasks._native_evidence(path, stored, step) == (False, None)


# ── Calls the S2 block skips (mutant survivors, issue 11 S2) ─────────────────


def _dispatch(monkeypatch, session, tool, args):
    from harness.loop import dispatch_tool_call

    monkeypatch.setenv("PYPSA_GUI_ANSWER_ASSURANCE_MODE", "disabled")
    frames = []
    for event, data in dispatch_tool_call(
        session, {"id": uuid.uuid4().hex, "name": tool, "input": args}, [], guided=True
    ):
        frames.append((event, data))
        if event == "tool_pending_confirmation":
            session.record_decision(data["confirmation_token"], "approve")
    (result,) = [d["result"] for e, d in frames if e == "tool_result"]
    return result


def test_a_checked_turn_gets_its_own_projection_not_the_block(monkeypatch, baseline):  # noqa: F811
    from types import SimpleNamespace

    monkeypatch.setitem(chat_tools.DISPATCHERS, UNVERIFIED, lambda **kw: {"ok": True})
    session = ChatSession()
    session.assurance_turn = SimpleNamespace(
        tool_guard=lambda *_a: True,
        capture=lambda *_a, **_k: None,
        result_projection=lambda tool, result, tuid: {"_assurance": {"checked": True}},
    )
    result = _dispatch(monkeypatch, session, UNVERIFIED, {"title": "Evidence"})
    assert result["_assurance"] == {"checked": True}
    assert "_outcome" not in result


def test_an_external_call_gets_no_block(monkeypatch, baseline):  # noqa: F811
    from harness import mcp_client

    monkeypatch.setitem(chat_tools.DISPATCHERS, UNVERIFIED, lambda **kw: {"ok": True})
    monkeypatch.setattr(
        mcp_client,
        "server_for",
        lambda session, tool: "srv" if tool == UNVERIFIED else None,
    )
    result = _dispatch(monkeypatch, ChatSession(), UNVERIFIED, {"title": "Evidence"})
    assert "_outcome" not in result


def test_a_model_object_result_is_read_as_a_dict_and_blocked(monkeypatch, baseline):  # noqa: F811
    from pydantic import BaseModel

    class Made(BaseModel):
        report_id: str

    monkeypatch.setitem(
        chat_tools.DISPATCHERS, UNVERIFIED, lambda **kw: Made(report_id="r1")
    )
    result = _dispatch(monkeypatch, ChatSession(), UNVERIFIED, {"title": "Evidence"})
    assert result["report_id"] == "r1"
    assert result["_outcome"]["outcome"] == "unverified"


def test_only_live_completed_steps_count_as_unchecked(session):
    task = chat_tools.start_task(
        title="Reports",
        request_id="s2-live-only",
        steps=[
            {"id": "old", "tool": UNVERIFIED, "args": {"title": "Old"}},
            {"id": "open", "tool": UNVERIFIED, "args": {"title": "Open"}},
        ],
    )
    with tasks._LOCK:
        path, stored = tasks._read(task["task_id"])
        stored["steps"][0].update(status="completed", superseded=True)
        stored["steps"][1].update(status="failed")
        tasks._save(path, stored)
    view = tasks._view(stored)
    assert "verified" not in view and "unverified_steps" not in view
    entries = {s["id"]: s for s in view["steps"]}
    assert entries["old"]["verified"] is False  # it ran, unchecked; the rollup skips it
    assert "verified" not in entries["open"]  # it never completed


def test_a_read_back_step_without_a_late_receipt_uses_its_re_read(session, monkeypatch):
    """No late return: the step falls through to its independent evidence."""
    from harness import edit_card

    task = chat_tools.start_task(
        title="Edit",
        request_id="s2-no-late",
        steps=[{"id": "edit", "tool": READ_BACK, "args": UPDATE}],
    )
    path, stored = tasks._read(task["task_id"])
    step = stored["steps"][0]
    step.update(status="uncertain", receipt={"rows": []})
    read = {"verified": True, "rows": []}
    monkeypatch.setattr(edit_card, "reread", lambda tool_name, args, earlier: read)
    assert tasks._native_evidence(path, stored, step) == (True, {"_edit_receipt": read})
