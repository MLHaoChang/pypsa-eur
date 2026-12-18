"""FP-OLD-1 slice B pins for the harness and results-workbook stored-copy sites (`.scratch/fingerprint-recipes/`):
each compares a fingerprint stored earlier (a contract, a receipt, a case spec, an experiment preflight, a UI
action) with the current inputs' digest.

Each test reads the immutable v1 fixture project under a newer test-only recipe (`stamped`), so the newest
digest moves while the v1 stamps stay the inputs' own. The site must still read them as current; one that
compared with the newest digest alone fails here. Where cheap, an input edit still reads stale. Everything
around the compare is stubbed so the pin reaches it."""

from __future__ import annotations

import contextlib
import threading
import types
import uuid

import pytest
from fastapi import HTTPException

from services import workflow_tools as W
from tests import test_input_recipes_sites as sites
from tests.test_input_recipes_sites import V1, active, edit

stamped = sites.stamped  # the fixture, shared

PID = str(uuid.uuid4())


class Reached(Exception):
    """The site's compare passed and the code went on."""


def reached(*_args, **_kwargs):
    raise Reached()


def acting(monkeypatch, child=None, saved=None):
    """A signed-in user that may open `child`, whose saved context is `saved`."""
    from services import chat_tools, project_registry

    monkeypatch.setattr(
        chat_tools, "_acting", contextlib.contextmanager(lambda: (yield (None, None)))
    )
    monkeypatch.setattr(
        project_registry, "resolve_project", lambda db, user, ref: child
    )
    if saved is not None:
        monkeypatch.setattr(W, "_load_context", lambda project: saved)


# ── harness/sensitivity_comparison.py `_read` + `_reasons` (and headline_delta) ────────────


def _sc_read(monkeypatch, ctx):
    from harness import sensitivity_comparison as sc
    from services import chat_tools

    monkeypatch.setattr(
        chat_tools, "get_project_results_summary", lambda pid: {"has_solve": True}
    )
    monkeypatch.setattr(chat_tools, "_model_to_dict", lambda value: value)
    monkeypatch.setattr(W, "_load_context", lambda project: ctx)
    monkeypatch.setattr(W, "solve_freshness", lambda c: {"results_current": True})
    return sc._read(types.SimpleNamespace(id=PID))


def test_sensitivity_reasons_find_a_v1_case_spec_current(stamped, monkeypatch):
    from harness import sensitivity_comparison as sc

    spec = {"input_fingerprint": V1[0], "baseline_fingerprint": V1[0]}
    read = _sc_read(monkeypatch, stamped)
    assert read["fingerprint"] != V1[0]
    assert sc._reasons(read, read, spec) == []
    edit(stamped)
    read = _sc_read(monkeypatch, stamped)
    assert {"case_inputs_changed", "baseline_changed"} <= set(
        sc._reasons(read, read, spec)
    )


# ── routers/results.py `_workbook_scenarios` base_basis + results_workbook/scenarios.py:306 ──


def test_workbook_base_basis_carries_the_vouching_digests(stamped, monkeypatch):
    from routers import results
    from services.results_workbook import scenarios

    stamped.project_uuid = PID
    active(monkeypatch, stamped)
    seen = {}
    monkeypatch.setattr(
        scenarios,
        "gather_scenarios",
        lambda pid, basis, **k: seen.setdefault("basis", basis),
    )
    monkeypatch.setattr(
        scenarios, "gather_experiments", lambda pid, basis, scen, **k: None
    )
    results._workbook_scenarios(
        {"mode": "lopf"}, stamped.network, {"results_current": True}
    )
    basis = seen["basis"]
    assert basis["fingerprint"] != V1[0] and V1[0] in basis["digests"]


def _experiment_run(monkeypatch, base_basis):
    from harness import experiment_comparison as xc
    from harness import sensitivity_comparison as sc
    from services.results_workbook import scenarios

    acting(monkeypatch, child=types.SimpleNamespace(id=PID))
    monkeypatch.setattr(xc, "adapter_available", lambda record: True)
    monkeypatch.setattr(xc, "_start", lambda record: {"status": "completed"})
    monkeypatch.setattr(xc, "_verify", lambda root, record, ledger, out: {})
    monkeypatch.setattr(
        sc, "_read", lambda project: (_ for _ in ()).throw(ValueError())
    )
    record = {"preflight": {"input_fingerprint": V1[0]}}
    run = scenarios._experiment_run(
        None, record, {"case_project_id": PID}, True, base_basis, "c", None
    )
    return run.reasons


def test_workbook_experiment_run_finds_a_v1_baseline_current(stamped, monkeypatch):
    def basis():
        fingerprint, digests = W.input_digest_set(stamped)
        return {"fingerprint": fingerprint, "digests": digests, "ok": True}

    # Past the baseline check: the (stubbed) case read is what fails.
    assert _experiment_run(monkeypatch, basis()) == ["case_unavailable"]
    edit(stamped)
    assert _experiment_run(monkeypatch, basis()) == ["baseline_changed"]


# ── harness/effects.py reserve / execute / reconcile ──────────────────────────────────────


@pytest.fixture
def effect(stamped, monkeypatch, tmp_path):
    """A confirmed `update_component` contract written against the v1 digest, and the saved records."""
    from harness import effects, rollout
    from services import assurance_records as records

    stamped.project_uuid = PID
    stamped.solver_state["status"] = "completed"
    active(monkeypatch, stamped)
    monkeypatch.setattr(rollout, "effects_enabled", lambda: True)
    monkeypatch.setattr(effects, "network_guard", contextlib.nullcontext)
    monkeypatch.setattr(effects, "transaction", lambda path: contextlib.nullcontext())
    monkeypatch.setattr(records, "_path", lambda owner, oid: tmp_path / f"{oid}.json")
    monkeypatch.setattr(records, "authorize", lambda owner, project: None)
    saved = []
    monkeypatch.setattr(records, "save", lambda record, oid: saved.append(dict(record)))
    args = {
        "component_class": "Generator",
        "name": "gt",
        "attrs": {"marginal_cost": 50.0},
    }
    contract = {
        "operation_id": str(uuid.uuid4()),
        "project_id": PID,
        "tool_name": "update_component",
        "arguments": args,
        "before_sha256": V1[0],
    }
    turn = types.SimpleNamespace(
        operation_contract=contract,
        owner="o",
        effect_pending=False,
        reservation_nonce="n",
        operations={},
        session=types.SimpleNamespace(abort_event=threading.Event()),
    )
    return types.SimpleNamespace(
        ctx=stamped, turn=turn, contract=contract, args=args, saved=saved
    )


def test_effect_reserve_accepts_a_v1_contract(effect):
    from harness import effects

    assert effects.reserve(effect.turn, effect.args) is True
    assert effect.saved[-1]["before_sha256"] == V1[0]
    edit(effect.ctx)
    with pytest.raises(HTTPException):
        effects.reserve(effect.turn, effect.args)


def test_effect_execute_accepts_a_v1_contract(effect, monkeypatch):
    from harness import effects
    from services import assurance_records as records

    after = W._network_input_fingerprint(effect.ctx)  # a handler that changes nothing
    existing = {
        "contract_sha256": records.digest(effect.contract),
        "outcome": "reserved",
        "reservation_nonce": "n",
        "expected_after_sha256": after,
        "before_sha256": V1[0],
    }
    monkeypatch.setattr(effects, "operation", lambda owner, oid: dict(existing))
    note = {"ctx": effect.ctx}  # the gate's note; this test is about the digest
    out = effects.execute(
        effect.turn, "update_component", effect.args, lambda **a: {}, gate_note=note
    )
    assert out["_assurance"]["outcome"] == "completed"
    edit(effect.ctx)
    with pytest.raises(HTTPException):
        effects.execute(
            effect.turn, "update_component", effect.args, lambda **a: {}, gate_note=note
        )
    assert effect.saved[-1]["verification"] == "rejected_before_execution"


@pytest.mark.parametrize("v1_is", ["expected_after_sha256", "before_sha256"])
def test_effect_reconcile_reads_a_v1_record_back(effect, monkeypatch, v1_is):
    from harness import effects

    record = {
        "contract_sha256": "c",
        "project_id": PID,
        "outcome": "uncertain",
        "finished_at": 1.0,
        "expected_after_sha256": "a" * 64,
        "before_sha256": "b" * 64,
        v1_is: V1[0],
    }
    monkeypatch.setattr(effects, "operation", lambda owner, oid: dict(record))
    got = effects.reconcile("o", "x", "c")
    assert got["outcome"] == (
        "completed" if v1_is == "expected_after_sha256" else "failed"
    )
    assert (
        got["actual_after_sha256"] == V1[0]
    )  # the recorded stamp, never a recomputed one
    edit(effect.ctx)
    with pytest.raises(HTTPException):
        effects.reconcile("o", "x", "c")


# ── harness/experiment_execution.py `_observe`, `advance_experiment`, `_invoke` ─────────────


def test_experiment_observe_finds_a_v1_case_current(stamped, monkeypatch):
    from harness import experiment_execution as engine
    from routers import solve_queue
    from services import dispatch_status, project_registry

    child = types.SimpleNamespace(id=PID, parent_project_id="base", name="case")
    acting(monkeypatch, child=child, saved=stamped)
    monkeypatch.setattr(project_registry, "registry_key", lambda project: "k")
    monkeypatch.setattr(
        solve_queue,
        "_visible_job_or_404",
        lambda db, user, job_id: {
            "project_key": "k",
            "kind": "solve",
            "status": "completed",
        },
    )
    monkeypatch.setattr(
        W, "solve_freshness", lambda c: {"inputs_changed_since_solve": False}
    )
    monkeypatch.setattr(dispatch_status, "dispatch_status", lambda n: "fresh")
    monkeypatch.setattr(W, "_active_job", lambda project: None)
    monkeypatch.setattr(project_registry, "project_dir", reached)
    record = {
        "project_id": "base",
        "preflight": {"case_checks": [{"exact_input_fingerprint": V1[1]}]},
    }
    ledger = {
        "job_id": "j",
        "status": "submitted",
        "case_project_id": PID,
        "case_name": "case",
    }
    with pytest.raises(Reached):
        engine._observe(record, ledger)
    edit(stamped)
    assert (
        engine._observe(record, ledger)["last_error"] == "experiment_case_input_drift"
    )


def _single_case(monkeypatch, stamped):
    from harness import experiment_execution as engine
    from services import dirty_state
    from services import experiments as ex

    acting(monkeypatch, child=types.SimpleNamespace(id="base"), saved=stamped)
    monkeypatch.setattr(dirty_state, "is_dirty", lambda ctx: False)
    monkeypatch.setattr(engine, "network_guard", contextlib.nullcontext)
    monkeypatch.setattr(ex, "_transaction", lambda root: contextlib.nullcontext())
    monkeypatch.setattr(ex, "_public_preflight", lambda record: {"status": "validated"})
    monkeypatch.setattr(
        ex.PyPSAService, "get_active_context", staticmethod(lambda: stamped)
    )
    return {
        "project_id": "base",
        "domain": "network",
        "cases": [{}],
        "version": 2,
        "preflight": {"exact_input_fingerprint": V1[1]},
    }


def test_experiment_advance_arms_a_v1_baseline(stamped, monkeypatch):
    from harness import experiment_execution as engine
    from services import chat_tools

    record = _single_case(monkeypatch, stamped)
    monkeypatch.setattr(chat_tools, "chat_session", lambda: types.SimpleNamespace())
    monkeypatch.setattr(engine, "_load", lambda eid, case_id=None: (None, record))
    monkeypatch.setattr(engine, "_read", lambda root, record: None)
    monkeypatch.setattr(engine, "_new", reached)
    with pytest.raises(Reached):
        engine.advance_experiment("e")
    edit(stamped)
    with pytest.raises(HTTPException) as refused:
        engine.advance_experiment("e")
    assert refused.value.detail["error_kind"] == "experiment_baseline_not_saved"


def test_experiment_sweep_admission_takes_a_v1_baseline(stamped, monkeypatch):
    from harness import experiment_execution as engine
    from services import project_registry

    record = _single_case(monkeypatch, stamped)
    args = {"case": 1}
    ledger = {"job_id": None, "cancelled": False, "status": "ready", "attempts": []}
    monkeypatch.setattr(engine, "_load", lambda eid, case_id=None: (None, record))
    monkeypatch.setattr(engine, "_read", lambda root, record: dict(ledger, attempts=[]))
    monkeypatch.setattr(engine, "_submission", lambda record: args)
    monkeypatch.setattr(engine, "_budget", lambda record, ledger: True)
    monkeypatch.setattr(engine, "_name", lambda record: "case")
    monkeypatch.setattr(project_registry, "find_project", lambda db, user, name: None)
    monkeypatch.setattr(engine, "_save", reached)
    session = types.SimpleNamespace(experiment_project_id="base")
    with pytest.raises(Reached):
        engine._invoke(session, "e", "run_sensitivity_sweep", args, None)
    edit(stamped)
    with pytest.raises(HTTPException) as refused:
        engine._invoke(session, "e", "run_sensitivity_sweep", args, None)
    assert refused.value.detail["error_kind"] == "experiment_baseline_not_saved"


# ── harness/experiment_two_case.py `advance` ─────────────────────────────────────────────


def test_two_case_advance_arms_a_v1_baseline(stamped, monkeypatch):
    from harness import experiment_two_case as two

    _single_case(monkeypatch, stamped)
    record = {
        "project_id": "base",
        "version": 2,
        "preflight": {"exact_input_fingerprint": V1[1]},
    }
    monkeypatch.setattr(two, "_read", lambda root, record: None)
    monkeypatch.setattr(two, "_template", reached)
    with pytest.raises(Reached):
        two.advance(None, record, types.SimpleNamespace())
    edit(stamped)
    with pytest.raises(HTTPException) as refused:
        two.advance(None, record, types.SimpleNamespace())
    assert refused.value.detail["error_kind"] == "experiment_baseline_not_saved"


# ── harness/experiment_reconciliation.py `_recover` ──────────────────────────────────────


@pytest.mark.parametrize("phase", ["child_created", "child_saved"])
def test_reconciliation_recovers_a_v1_case(stamped, monkeypatch, tmp_path, phase):
    from harness import experiment_execution as engine
    from harness import experiment_reconciliation as rec
    from services import experiments as ex
    from services import project_registry

    child = types.SimpleNamespace(id=PID, parent_project_id="base", name="case")
    acting(monkeypatch, child=child, saved=stamped)
    monkeypatch.setattr(engine, "_name", lambda record: "case")
    monkeypatch.setattr(engine, "_submission", lambda record: {"cases": [{"c": 1}]})
    monkeypatch.setattr(project_registry, "project_dir", lambda project: tmp_path)
    monkeypatch.setattr(
        ex,
        "_read_json",
        lambda path: {
            "baseline_id": "base",
            "baseline_fingerprint": "b",
            "input_fingerprint": "i",
            "case": {"c": 1},
        },
    )
    record = {
        "project_id": "base",
        "preflight": {
            "exact_input_fingerprint": V1[1],
            "input_fingerprint": "b",
            "case_checks": [
                {"exact_input_fingerprint": V1[1], "input_fingerprint": "i"}
            ],
        },
    }
    ledger = {"case_project_id": None, "job_id": None}
    proof = {"phase": phase, "finished": False, "case_project_id": PID}
    data, verdict = rec._recover(record, ledger, proof)
    assert (verdict, data["case_project_id"]) == ("partial_effects", PID)
    edit(stamped)
    assert rec._recover(record, ledger, proof)[1] == "unresolved"


# ── harness/experiment_comparison.py `_load_case` ────────────────────────────────────────


def test_comparison_loads_a_v1_case(stamped, monkeypatch):
    from harness import experiment_comparison as xc
    from services import project_registry, run_evidence

    acting(monkeypatch, child=types.SimpleNamespace(id=PID))
    monkeypatch.setattr(project_registry, "project_dir", lambda project: None)
    monkeypatch.setattr(run_evidence, "_load_run", lambda root, pid, run_id: None)
    record = {"preflight": {"case_checks": [{"exact_input_fingerprint": V1[1]}]}}
    data = {"case_project_id": PID, "run_id": "r"}
    with pytest.raises(xc.EvidenceChanged):  # past the receipt check
        xc._load_case(record, data, saved=stamped)
    edit(stamped)
    with pytest.raises(xc.ReceiptMismatch):
        xc._load_case(record, data, saved=stamped)


# ── harness/navigation.py `acknowledge` ─────────────────────────────────────────────────


def test_navigation_ack_takes_a_v1_action(stamped, monkeypatch, tmp_path):
    from harness import navigation
    from services import assurance_records as records

    stamped.project_uuid = PID
    active(monkeypatch, stamped)
    monkeypatch.setattr(navigation, "network_guard", contextlib.nullcontext)
    monkeypatch.setattr(
        navigation, "transaction", lambda path: contextlib.nullcontext()
    )
    monkeypatch.setattr(records, "_path", lambda owner, oid: tmp_path / f"{oid}.json")
    body = {
        "version": 1,
        "action_id": "a",
        "turn_id": "t",
        "binding_generation": 0,
        "target": {"panel_id": "results"},
    }
    record = {
        **body,
        "session_id": "s",
        "project_id": PID,
        "input_sha256": V1[0],
        "outcome": "submitted",
    }
    monkeypatch.setattr(records, "load", lambda owner, oid, kind: dict(record))
    saved = []
    monkeypatch.setattr(records, "save", lambda value, oid: saved.append(value))
    assert navigation.acknowledge(PID, body)["outcome"] == "completed"
    assert saved[-1]["input_sha256"] == V1[0]
    edit(stamped)
    with pytest.raises(HTTPException):
        navigation.acknowledge(PID, body)


# ── harness/navigation_join.py `join` ───────────────────────────────────────────────────


def test_navigation_join_shows_a_v1_solve(stamped):
    from harness import navigation_join

    binding = {
        "project_id": PID,
        "source": "lopf",
        "input_sha256": V1[1],
        "window_from": 0,
        "window_to": 1,
    }
    action = {
        "target": navigation_join.TARGET,
        "outcome": "completed",
        "version": 2,
        "source_binding": binding,
    }
    evidence = {
        "raw": {"index": ["a", "b"]},
        "scope": {"start": "a", "end": "b"},
        "project_id": PID,
    }
    scope = {"profile": "branch-loading/1"}
    assert (
        navigation_join.join(stamped, action, scope, evidence)["shows"]
        == "checked_evidence"
    )
    edit(stamped)
    assert (
        navigation_join.join(stamped, action, scope, evidence)["reason"]
        == "inputs_changed"
    )


# ── harness/run_shipped_engine.py `witness` ─────────────────────────────────────────────


def test_shipped_witness_takes_a_v1_case_record(stamped):
    from harness import run_shipped_engine as E

    case = {"digest": "d", "changes": []}
    record = {
        "shipped": {"digest": "d"},
        "input_fingerprint": V1[0],
        "baseline_fingerprint": "f" * 64,
    }
    assert E.witness(case, stamped, record) is None
    assert "are the base's" in E.witness(
        case, stamped, {**record, "baseline_fingerprint": V1[0]}
    )
    edit(stamped)
    assert "changed after" in E.witness(case, stamped, record)
