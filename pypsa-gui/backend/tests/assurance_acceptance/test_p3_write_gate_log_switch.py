"""The write gate's change log, project pin and undo marks (AA 49 PR 1).

Item 2: a rolled-back row write leaves no change-log entry; a committed one
logs once; outside a gated write (HTTP routes, off the gate's thread) the
entry is written at once, as before.
Item 3: the handler resolves to the gate's context even when the turn's
active project switches mid-handler, and the switch rolls the write back.
Item 5: a rolled-back call keeps its undo step when a later call of the turn
skipped its own push for it.
"""

# ruff: noqa: F811 - `baseline` is the imported fixture, taken by name

from __future__ import annotations

import threading

import pytest

from harness import outcomes, write_gate
from services import change_log_service, chat_tools, dirty_state, undo_service
from services.pypsa_service import PyPSAService
from tests.assurance_acceptance.test_p3_raise_and_extra import (
    UPDATE,
    _frames,
    _net,
    _result,
    _wrap,
)
from tests.assurance_acceptance.test_p3_write_gate import _fingerprint, _set_bus_v_nom
from tests.test_workflow_tools import baseline, helpers_state  # noqa: F401

DELETE_L1 = {"component_class": "Load", "name": "L1"}


def _deleted(name: str) -> list[dict]:
    return [
        e
        for e in change_log_service.get_all()
        if e["action"] == "delete" and e["name"] == name
    ]


# ── item 2: the change log waits for the commit ─────────────────────────────


def test_a_rolled_back_delete_leaves_no_change_log_entry(baseline, monkeypatch):
    change_log_service.clear()
    _wrap(monkeypatch, "delete_component", after=_set_bus_v_nom)
    block = _result(_frames(monkeypatch, "delete_component", DELETE_L1))["_outcome"]
    assert (block["outcome"], block["reason"]) == ("denied", "extra_edits")
    assert "L1" in _net().loads.index
    assert _deleted("L1") == []


def test_a_delete_that_raises_leaves_no_change_log_entry(baseline, monkeypatch):
    change_log_service.clear()
    _wrap(monkeypatch, "delete_component", raises=True)
    _frames(monkeypatch, "delete_component", DELETE_L1)
    assert "L1" in _net().loads.index
    assert _deleted("L1") == []


def test_a_committed_delete_logs_once(baseline, monkeypatch):
    change_log_service.clear()
    block = _result(_frames(monkeypatch, "delete_component", DELETE_L1))["_outcome"]
    assert block["outcome"] == "completed", block.get("paths_extra")
    assert len(_deleted("L1")) == 1


def test_outside_a_gated_write_the_entry_is_written_at_once(baseline):
    change_log_service.clear()
    chat_tools.DISPATCHERS["delete_component"](**DELETE_L1)
    assert len(_deleted("L1")) == 1


def test_a_log_off_the_gates_thread_is_written_at_once_and_never_raises(baseline):
    change_log_service.clear()
    note = outcomes.note_write("bulk_update_components", UPDATE)
    seen = []

    def other_thread():
        change_log_service.log("delete", "Load", "elsewhere", "off the gate's thread")
        seen.append(len(_deleted("elsewhere")))

    def handler():
        chat_tools.bulk_update_components("Generator", ["G1"], {"marginal_cost": 61.5})
        t = threading.Thread(target=other_thread)
        t.start()
        t.join()

    write_gate.wrap(handler, note, dirty_before=False)()
    assert seen == [1]  # written while the gate still held the write


# ── item 3: the handler is pinned to the gate's context ─────────────────────


@pytest.fixture
def turn_cell(baseline):
    """The turn cell `routers/chat.py` binds: one list the turn's threads share."""
    cell = [PyPSAService.get_active_context()]
    token = PyPSAService._turn_cell.set(cell)
    yield cell
    PyPSAService._turn_cell.reset(token)


def _switch_mid_handler(monkeypatch, cell, *, staged: bool):
    """A handler that writes, has the turn's shared cell switched to another
    project under it (as another thread of the turn would), then writes again."""
    if not staged:
        monkeypatch.setattr(write_gate, "MAX_BACKUP_CELLS", 0)
    ctx = PyPSAService.get_active_context()
    other = PyPSAService.build_context()
    note = outcomes.note_write("bulk_update_components", UPDATE)
    dirty_state.clear()
    before, other_before = _fingerprint(ctx), _fingerprint(other)
    resolved = []

    def handler():
        chat_tools.bulk_update_components("Generator", ["G1"], {"marginal_cost": 61.5})
        cell[0] = other  # the switch
        resolved.append(PyPSAService.get_active_context())
        PyPSAService.get_network().generators.at["G1", "marginal_cost"] = 61.5

    return ctx, other, note, before, other_before, resolved, handler


def test_a_switch_during_the_handler_rolls_back_and_refuses(turn_cell, monkeypatch):
    ctx, other, note, before, other_before, resolved, handler = _switch_mid_handler(
        monkeypatch, turn_cell, staged=True
    )
    with pytest.raises(write_gate.ProjectSwitched):
        write_gate.wrap(handler, note, dirty_before=False)()
    assert resolved == [ctx]  # the handler never saw the other project
    assert note["gate"]["refused"] == "project_switched_mid_write"
    assert _fingerprint(ctx) == before
    assert _fingerprint(other) == other_before
    assert ctx.write_epoch.value % 2 == 0


def test_over_the_cap_a_switch_still_writes_only_the_noted_project(
    turn_cell, monkeypatch
):
    ctx, other, note, before, other_before, resolved, handler = _switch_mid_handler(
        monkeypatch, turn_cell, staged=False
    )
    write_gate.wrap(handler, note, dirty_before=False)()
    assert resolved == [ctx]
    assert "refused" not in note["gate"]
    assert ctx.network.generators.at["G1", "marginal_cost"] == 61.5
    assert _fingerprint(other) == other_before


# ── item 5: the undo step a later call relies on ────────────────────────────


def _turn_with_a_pushed_step():
    from harness.session import ChatSession

    session = ChatSession()
    ctx = PyPSAService.get_active_context()
    token = undo_service.push(b"before", {})
    session._undo_snapshotted.append(ctx.undo)
    return session, ctx, token


def test_a_step_a_later_call_relies_on_survives_the_rollback(baseline):
    from harness.loop import _snapshot_for_turn_undo

    session, ctx, token = _turn_with_a_pushed_step()
    depth = undo_service.depth()
    # Call B, dispatched while call A is still in the gate: it skips its push.
    assert _snapshot_for_turn_undo(session, "bulk_update_components") is None
    assert undo_service.depth() == depth
    write_gate._drop_undo_step(ctx, session, token)  # call A rolls back
    assert undo_service.depth() == depth  # B's edit keeps a step
    assert ctx.undo in session._undo_snapshotted


def test_an_unrelied_step_is_dropped_and_the_next_call_pushes(baseline):
    from harness.loop import _snapshot_for_turn_undo

    session, ctx, token = _turn_with_a_pushed_step()
    depth = undo_service.depth()
    write_gate._drop_undo_step(ctx, session, token)
    assert undo_service.depth() == depth - 1
    assert ctx.undo not in session._undo_snapshotted
    assert _snapshot_for_turn_undo(session, "bulk_update_components") is not None
    assert undo_service.depth() == depth
    assert session._undo_relied == []
