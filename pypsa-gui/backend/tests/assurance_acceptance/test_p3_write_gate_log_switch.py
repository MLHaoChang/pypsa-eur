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
import time
import uuid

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
CREATE_L2 = {"component_class": "Load", "components": [{"name": "L2", "bus": "B1"}]}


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


# ── GK B (99) plan conditions ───────────────────────────────────────────────


def test_a_log_append_that_raises_at_commit_never_fails_it_or_skips_the_disk(
    baseline, monkeypatch
):
    """Condition 1 (a): one queue, each step guarded."""

    class Broken(list):
        def append(self, _entry):
            raise RuntimeError("audit store down")

    monkeypatch.setattr(change_log_service, "_entries", Broken())
    note = outcomes.note_write("bulk_update_components", UPDATE)
    disk = []

    def handler():
        chat_tools.bulk_update_components("Generator", ["G1"], {"marginal_cost": 61.5})
        change_log_service.log("update", "Generator", "G1", "queued, then raises")
        assert write_gate.defer_disk(disk.append, "purged")

    write_gate.wrap(handler, note, dirty_before=False)()
    assert disk == ["purged"]
    assert _net().generators.at["G1", "marginal_cost"] == 61.5


def test_a_purge_that_raises_still_writes_the_entry(baseline, monkeypatch):
    """Condition 5 (d): a failing footprint purge leaves the committed
    delete's change-log entry in place."""
    from services import site_service

    def broken(*_args, **_kw):
        raise OSError("disk full")

    monkeypatch.setattr(site_service, "remove_asset_footprint_on_disk", broken)
    change_log_service.clear()
    block = _result(_frames(monkeypatch, "delete_component", DELETE_L1))["_outcome"]
    assert block["outcome"] == "completed", block.get("paths_extra")
    assert len(_deleted("L1")) == 1


def _switch_frames(monkeypatch, cell):
    """One real dispatch whose handler writes, then has the turn switched."""
    other = PyPSAService.build_context()
    real = chat_tools.DISPATCHERS["bulk_update_components"]

    def handler(**kw):
        out = real(**kw)
        cell[0] = other
        return out

    monkeypatch.setitem(chat_tools.DISPATCHERS, "bulk_update_components", handler)
    return _frames(monkeypatch, "bulk_update_components", UPDATE)[0]


def test_a_switch_mid_write_reads_failed_with_its_reason(turn_cell, monkeypatch):
    """Condition 2 (c): rolled back, so failed, never uncertain or completed."""
    ctx = turn_cell[0]
    frames = _switch_frames(monkeypatch, turn_cell)
    (error,) = [d for e, d in frames if e == "tool_error"]
    assert error["error_kind"] == "project_switched_mid_turn"
    assert error["_outcome"]["outcome"] == "failed"
    assert error["_outcome"]["reason"] == "project_switched_mid_write"
    assert ctx.network.generators.at["G1", "marginal_cost"] != 61.5


def test_a_switch_before_the_gate_reads_failed_too(baseline):
    note = outcomes.note_write("bulk_update_components", UPDATE)
    note["gate"] = {"refused": "project_switched_mid_turn"}
    block = outcomes.project_raised(note)
    assert (block["outcome"], block["reason"]) == (
        "failed",
        "project_switched_mid_turn",
    )


def test_over_the_cap_the_outcome_names_the_project_the_write_went_to(
    turn_cell, monkeypatch
):
    """Condition 2 (d): the read judges the noted project, not the active one."""
    monkeypatch.setattr(write_gate, "MAX_BACKUP_CELLS", 0)
    ctx = turn_cell[0]
    block = _result(_switch_frames(monkeypatch, turn_cell))["_outcome"]
    assert block["outcome"] == "completed", block
    assert block["project"] == ctx.loaded_project
    assert ctx.network.generators.at["G1", "marginal_cost"] == 61.5


def test_a_mark_relied_on_in_one_turn_keeps_no_step_in_the_next(baseline):
    """Condition 5 (a)."""
    from harness.loop import _snapshot_for_turn_undo

    session, ctx, _token = _turn_with_a_pushed_step()
    assert _snapshot_for_turn_undo(session, "bulk_update_components") is None
    assert session._undo_relied  # relied on in turn 1
    session.reset_turn_undo()  # turn 2
    assert session._undo_relied == [] and session._undo_snapshotted == []
    depth = undo_service.depth()
    token = _snapshot_for_turn_undo(session, "bulk_update_components")
    assert token is not None and undo_service.depth() == depth + 1
    write_gate._drop_undo_step(ctx, session, token)  # an unrelied rollback
    assert undo_service.depth() == depth


def test_forgetting_the_turns_step_forgets_its_reliance(baseline):
    from harness.loop import _forget_turn_undo, _snapshot_for_turn_undo

    session, ctx, _token = _turn_with_a_pushed_step()
    _snapshot_for_turn_undo(session, "bulk_update_components")
    _forget_turn_undo(session)
    assert session._undo_relied == [] and session._undo_snapshotted == []


def _wait_for(predicate, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


def test_a_late_rollback_keeps_the_step_a_later_call_relied_on(baseline, monkeypatch):
    """Condition 5 (b), end to end: call A times out inside the gate, call B
    skips its push, A rolls back; undo then restores the state before B."""
    from harness import budget as harness_budget
    from harness.loop import dispatch_tool_call
    from harness.session import ChatSession

    monkeypatch.setenv("PYPSA_GUI_ANSWER_ASSURANCE_MODE", "disabled")
    monkeypatch.setattr(harness_budget, "PER_TOOL_TIMEOUT_SECONDS", 0.2)
    release = threading.Event()
    real = chat_tools.DISPATCHERS["bulk_update_components"]

    def handler(**kw):  # call A: lands late, with an extra edit
        release.wait(10)
        out = real(**kw)
        _set_bus_v_nom()
        return out

    monkeypatch.setitem(chat_tools.DISPATCHERS, "bulk_update_components", handler)
    n = _net()
    cost, v_nom = n.generators.at["G1", "marginal_cost"], n.buses.at["B1", "v_nom"]
    depth = undo_service.depth()
    session = ChatSession()

    def call(tool, args):
        out = []
        for event, data in dispatch_tool_call(
            session,
            {"id": uuid.uuid4().hex, "name": tool, "input": args},
            [],
            guided=True,
        ):
            if event == "tool_pending_confirmation":
                session.record_decision(data["confirmation_token"], "approve")
            out.append((event, data))
        return out

    try:
        frames_a = call("bulk_update_components", UPDATE)
        assert [d["error_kind"] for e, d in frames_a if e == "tool_error"] == [
            "tool_timeout"
        ]
        # B: waits on A's lock, so it times out too and lands late.
        call("batch_create_components", CREATE_L2)
        assert undo_service.depth() == depth + 1  # B pushed nothing of its own
        assert session._undo_relied  # B relies on A's step
    finally:
        release.set()
    assert _wait_for(lambda: "L2" in _net().loads.index)
    assert _wait_for(lambda: _ctx_free(_ctx_of_net()))
    assert _net().buses.at["B1", "v_nom"] == v_nom  # A rolled back
    assert undo_service.depth() == depth + 1  # A's step kept: B relies on it
    chat_tools.undo_last()
    n = _net()
    assert "L2" not in n.loads.index  # B's edit undone
    assert n.generators.at["G1", "marginal_cost"] == cost  # A stays rolled back
    assert n.buses.at["B1", "v_nom"] == v_nom  # nothing earlier lost
    assert "L1" in n.loads.index
    assert undo_service.depth() == depth


def _ctx_of_net():
    return PyPSAService.get_active_context()


def _ctx_free(ctx) -> bool:
    free = []

    def probe():
        got = ctx.mutation_lock.acquire(timeout=0.05)
        free.append(got)
        if got:
            ctx.mutation_lock.release()

    t = threading.Thread(target=probe)
    t.start()
    t.join()
    return free == [True]


def test_over_the_cap_a_relied_step_reverts_the_unstaged_write_too(
    baseline, monkeypatch
):
    """Condition 5 (c): over the cap A is not rolled back, so its step (kept
    for B) reverts A's unstaged write along with B's."""
    from tests.assurance_acceptance.test_p3_write_gate import _two_writes

    monkeypatch.setattr(write_gate, "MAX_BACKUP_CELLS", 0)
    n = _net()
    cost, v_nom = n.generators.at["G1", "marginal_cost"], n.buses.at["B1", "v_nom"]
    depth = undo_service.depth()
    session, blocks = _two_writes(monkeypatch, True, False)
    assert blocks == ["partial", "completed"]  # A: unstaged_size_cap
    assert undo_service.depth() == depth + 1
    chat_tools.undo_last()
    n = _net()
    assert n.generators.at["G1", "marginal_cost"] == cost
    assert n.buses.at["B1", "v_nom"] == v_nom  # A's extra edit went too


# ── PR 2 follow-ups (GK B on PR 1) ──────────────────────────────────────────


def test_a_switch_during_the_read_back_rolls_back_and_refuses(turn_cell, monkeypatch):
    """The re-check runs just before the commit: a switch after the handler,
    while the gate reads the diff, is refused too, not only reported."""
    ctx = PyPSAService.get_active_context()
    other = PyPSAService.build_context()
    note = outcomes.note_write("bulk_update_components", UPDATE)
    before = _fingerprint(ctx)
    real = outcomes.read_write

    def switching_read(n):
        turn_cell[0] = other  # another thread of the turn switches projects
        return real(n)

    monkeypatch.setattr(outcomes, "read_write", switching_read)
    change_log_service.clear()
    with pytest.raises(write_gate.ProjectSwitched):
        write_gate.wrap(
            lambda: chat_tools.bulk_update_components(
                "Generator", ["G1"], {"marginal_cost": 61.5}
            ),
            note,
            dirty_before=False,
        )()
    assert note["gate"]["refused"] == "project_switched_mid_write"
    assert _fingerprint(ctx) == before
    assert change_log_service.get_all() == []  # the queued entry went back too


def test_a_deferred_entry_is_stamped_at_its_commit(baseline):
    """The timestamp is taken with the id, so History's times keep the ids'
    order even when an entry logged meanwhile commits first."""
    change_log_service.clear()
    queued: list = []
    token = write_gate._DEFERRED_DISK.set(queued)
    try:
        change_log_service.log(
            "delete", "Load", "early", "logged first, committed last"
        )
    finally:
        write_gate._DEFERRED_DISK.reset(token)
    time.sleep(0.002)
    change_log_service.log("delete", "Load", "late", "written at once")
    time.sleep(0.002)
    write_gate._run_deferred(queued)
    entries = sorted(change_log_service.get_all(), key=lambda e: e["id"])
    assert [e["name"] for e in entries] == ["late", "early"]
    assert entries[0]["timestamp"] < entries[1]["timestamp"]
