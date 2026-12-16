"""The checked-turn `update_component` and an extra edit (AA 49 item 1).

A checked turn runs `update_component` through `harness.effects.execute`
(`harness/loop.py`, `invoke_handler`), not the ordinary turn's row-write gate.
Its contract names one component's attributes. A handler that also changes a
path the contract did not name must read refused, and the network must be as
it was before the call: neither the extra cell nor the asked one stands.
"""

# ruff: noqa: F811 - `baseline` is the imported fixture, taken by name

from __future__ import annotations

import contextlib
import threading
import types
import uuid

import pytest
from fastapi import HTTPException

from harness import effects, outcomes, rollout, write_gate
from services import assurance_records as records, chat_tools, workflow_tools
from services.pypsa_service import PyPSAService
from tests.assurance_acceptance.test_p3_write_gate import _fingerprint
from tests.test_workflow_tools import baseline, helpers_state  # noqa: F401

ARGS = {"component_class": "Generator", "name": "G1", "attrs": {"marginal_cost": 61.5}}


def _net():
    return PyPSAService.get_active_context().network


@pytest.fixture
def checked(baseline, monkeypatch, tmp_path):
    """A reserved `update_component` contract on the baseline project; the
    operation records live in a dict."""
    ctx = PyPSAService.get_active_context()
    store: dict = {}
    monkeypatch.setattr(rollout, "effects_enabled", lambda: True)
    monkeypatch.setattr(effects, "network_guard", contextlib.nullcontext)
    monkeypatch.setattr(effects, "transaction", lambda path: contextlib.nullcontext())
    monkeypatch.setattr(records, "_path", lambda owner, oid: tmp_path / f"{oid}.json")
    monkeypatch.setattr(records, "authorize", lambda owner, project: None)
    monkeypatch.setattr(
        records, "save", lambda record, oid: store.update({oid: dict(record)})
    )
    monkeypatch.setattr(effects, "operation", lambda owner, oid: dict(store[oid]))
    contract = {
        "version": 1,
        "operation_id": str(uuid.uuid4()),
        "project_id": ctx.project_uuid,
        "tool_name": "update_component",
        "arguments": ARGS,
        "before_sha256": workflow_tools._network_input_fingerprint(ctx),
    }
    turn = types.SimpleNamespace(
        operation_contract=contract,
        owner="o",
        effect_pending=False,
        reservation_nonce=None,
        operations={},
        session=types.SimpleNamespace(abort_event=threading.Event()),
    )
    assert effects.reserve(turn, ARGS) is True
    return types.SimpleNamespace(turn=turn, store=store, oid=contract["operation_id"])


def _execute(checked, handler, *, gated=True):
    """`effects.execute` as `invoke_handler` calls it: the handler behind the
    gate, with the gate's note."""
    note = effects.note_for_gate(ARGS) if gated else None
    if gated:
        handler = write_gate.wrap(handler, note)
    return effects.execute(
        checked.turn, "update_component", ARGS, handler, gate_note=note
    )


def _with_extra(extra):
    real = chat_tools.DISPATCHERS["update_component"]

    def handler(**kw):
        out = real(**kw)
        extra()
        return out

    return handler


def _cells():
    """Every context field a write could touch, as a comparable digest."""
    return _fingerprint(PyPSAService.get_active_context())


def test_the_checked_write_on_its_own_completes(checked):
    out = _execute(checked, chat_tools.DISPATCHERS["update_component"])
    assert out["_assurance"]["outcome"] == "completed"
    assert _net().generators.at["G1", "marginal_cost"] == 61.5


@pytest.mark.parametrize(
    "extra",
    [
        pytest.param(
            lambda: _net().buses.at.__setitem__(("B1", "v_nom"), 220.0), id="input"
        ),
        pytest.param(
            lambda: _net().meta.__setitem__("note", "by the handler"), id="meta"
        ),
        pytest.param(lambda: _net().add("Carrier", "extra"), id="new-row"),
        pytest.param(
            lambda: _net().snapshot_weightings.iloc.__setitem__((0, 0), 7.0),
            id="snapshot-weightings",
        ),
    ],
)
def test_an_extra_edit_in_a_checked_turn_is_refused_and_rolled_back(checked, extra):
    before = _cells()
    with pytest.raises(HTTPException) as caught:
        _execute(checked, _with_extra(extra))
    assert caught.value.status_code == 409
    assert caught.value.detail["error_kind"] == "capability_unsupported"
    record = checked.store[checked.oid]
    assert record["outcome"] == "failed"
    assert record["verification"] == "rolled_back_extra_edits"
    assert record["paths_extra"]
    assert checked.turn.operations[checked.oid]["outcome"] == "failed"
    # Rolled back: neither the extra cell nor the asked one stands.
    assert _cells() == before


@pytest.mark.parametrize("note", ["none", "other-ctx"])
def test_a_checked_write_with_no_gate_on_its_context_never_runs(checked, note):
    """Fail closed: no gate note, or one for another context, refuses before
    the handler, and the reservation is left failed, never running."""
    gate_note = None if note == "none" else {"ctx": PyPSAService.build_context()}
    calls = []
    before = _cells()
    with pytest.raises(HTTPException) as caught:
        effects.execute(
            checked.turn,
            "update_component",
            ARGS,
            lambda **kw: calls.append(kw),
            gate_note=gate_note,
        )
    assert caught.value.detail["error_kind"] == "capability_unsupported"
    assert calls == []
    record = checked.store[checked.oid]
    assert (record["outcome"], record["verification"]) == (
        "failed",
        "rejected_before_execution",
    )
    assert _cells() == before


def _meta_extra():
    return _with_extra(lambda: _net().meta.__setitem__("note", "by the handler"))


def test_at_the_backup_cap_a_checked_write_is_still_staged(checked, monkeypatch):
    ctx = PyPSAService.get_active_context()
    monkeypatch.setattr(
        write_gate, "MAX_BACKUP_CELLS", write_gate.cells(ctx.network, ctx.user_ts)
    )
    before = _cells()
    with pytest.raises(HTTPException):
        _execute(checked, _meta_extra())
    assert checked.store[checked.oid]["verification"] == "rolled_back_extra_edits"
    assert _cells() == before


def test_above_the_backup_cap_only_the_fingerprint_judges(checked, monkeypatch):
    """The named gap: one cell over the cap the write runs unstaged, as before
    the gate. An extra non-input edit is not seen; the write completes."""
    ctx = PyPSAService.get_active_context()
    monkeypatch.setattr(
        write_gate, "MAX_BACKUP_CELLS", write_gate.cells(ctx.network, ctx.user_ts) - 1
    )
    out = _execute(checked, _meta_extra())
    assert out["_assurance"]["outcome"] == "completed"
    assert _net().meta["note"] == "by the handler"
    assert _net().generators.at["G1", "marginal_cost"] == 61.5


def test_above_the_backup_cap_an_extra_input_edit_still_reads_uncertain(
    checked, monkeypatch
):
    monkeypatch.setattr(write_gate, "MAX_BACKUP_CELLS", 0)
    with pytest.raises(HTTPException) as caught:
        _execute(
            checked,
            _with_extra(lambda: _net().buses.at.__setitem__(("B1", "v_nom"), 220.0)),
        )
    assert caught.value.detail["error_kind"] == "capability_unsupported"
    assert checked.store[checked.oid]["outcome"] == "uncertain"


def test_a_project_switch_mid_write_is_rolled_back_and_reads_failed(checked):
    ctx = PyPSAService.get_active_context()
    other = PyPSAService.build_context()
    cell = [ctx]
    token = PyPSAService._turn_cell.set(cell)
    real = chat_tools.DISPATCHERS["update_component"]

    def handler(**kw):
        out = real(**kw)
        cell[0] = other  # another thread of the turn switches projects
        return out

    try:
        before = _fingerprint(ctx)
        with pytest.raises(HTTPException):
            _execute(checked, handler)
        record = checked.store[checked.oid]
        assert (record["outcome"], record["verification"]) == (
            "failed",
            "project_switched_mid_write",
        )
        assert _fingerprint(ctx) == before
    finally:
        PyPSAService._turn_cell.reset(token)


def test_a_raise_after_the_write_is_rolled_back_and_reads_failed(checked):
    real = chat_tools.DISPATCHERS["update_component"]
    before = _cells()

    def handler(**kw):
        real(**kw)
        raise RuntimeError("broke after the write")

    with pytest.raises(RuntimeError):
        _execute(checked, handler)
    record = checked.store[checked.oid]
    assert (record["outcome"], record["verification"]) == (
        "failed",
        "rolled_back_on_raise",
    )
    assert _cells() == before


def test_through_the_loop_a_checked_extra_edit_is_refused_and_rolled_back(
    checked, monkeypatch
):
    """`invoke_handler` wraps the checked handler in the gate and hands
    `execute` its note: the same refusal, through the real dispatch seam."""
    from tests.assurance_acceptance.test_p3_raise_and_extra import _frames

    monkeypatch.setitem(
        chat_tools.DISPATCHERS,
        "update_component",
        _with_extra(lambda: _net().buses.at.__setitem__(("B1", "v_nom"), 220.0)),
    )
    # The loop reserves; the fixture's reservation is set aside for its own.
    checked.store.pop(checked.oid)
    checked.turn.reservation_nonce = None
    checked.turn.tool_guard = lambda *_a: True
    before = _cells()
    frames, _c = _frames(
        monkeypatch, "update_component", ARGS, assurance_turn=checked.turn
    )
    errors = [d for e, d in frames if e == "tool_error"]
    assert errors and errors[0]["error_kind"] == "capability_unsupported", frames
    record = checked.store[checked.oid]
    assert (record["outcome"], record["verification"]) == (
        "failed",
        "rolled_back_extra_edits",
    )
    assert record["paths_extra"] == ["/Bus/B1/v_nom"]
    assert _cells() == before


def test_a_diff_the_gate_cannot_read_rolls_back_a_checked_write(checked, monkeypatch):
    """Strict note: where an ordinary write would stand unjudged, a checked one
    goes back."""
    monkeypatch.setattr(
        outcomes, "read_write", lambda note: {"error": "readback_failed"}
    )
    before = _cells()
    with pytest.raises(HTTPException):
        _execute(checked, chat_tools.DISPATCHERS["update_component"])
    record = checked.store[checked.oid]
    assert (record["outcome"], record["verification"]) == (
        "failed",
        "rolled_back_unreadable",
    )
    assert _cells() == before


@pytest.mark.parametrize(
    "said", [{"error": "refused"}, {"ok": False}], ids=["error", "ok-false"]
)
def test_a_handler_that_says_it_failed_reads_uncertain(checked, said):
    """The fingerprint matches, yet the handler's own result says it did not
    finish: never a completion receipt."""
    real = chat_tools.DISPATCHERS["update_component"]

    def handler(**kw):
        real(**kw)
        return said

    with pytest.raises(HTTPException):
        _execute(checked, handler)
    assert checked.store[checked.oid]["outcome"] == "uncertain"


def test_a_raise_the_gate_never_saw_reads_uncertain(checked):
    """A gate note for this context, but no verdict on it: nothing says the
    write went back, so the raise reads uncertain."""
    note = effects.note_for_gate(ARGS)

    def handler(**kw):
        raise RuntimeError("before the gate ran")

    with pytest.raises(RuntimeError):
        effects.execute(checked.turn, "update_component", ARGS, handler, gate_note=note)
    assert checked.store[checked.oid]["outcome"] == "uncertain"


def test_an_ordinary_unreadable_diff_still_commits(baseline, monkeypatch):
    """`strict` is the checked turn's alone: an ordinary row write whose diff
    cannot be read stands, as before."""
    monkeypatch.setattr(
        outcomes, "read_write", lambda note: {"error": "readback_failed"}
    )
    note = outcomes.note_write(
        "bulk_update_components",
        {
            "component_class": "Generator",
            "names": ["G1"],
            "updates": {"marginal_cost": 61.5},
        },
    )
    write_gate.wrap(
        lambda: chat_tools.bulk_update_components(
            "Generator", ["G1"], {"marginal_cost": 61.5}
        ),
        note,
        dirty_before=False,
    )()
    assert not note["gate"]["rolled_back"]
    assert _net().generators.at["G1", "marginal_cost"] == 61.5
