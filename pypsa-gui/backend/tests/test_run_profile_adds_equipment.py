"""Regression coverage for a failed final margin apply and its rollback."""

import json
import threading
from types import SimpleNamespace

import pandas as pd
import pytest
from fastapi import HTTPException

from harness import continuation, run_loops
from services import assistant_tasks, run_gates, run_profiles

from tests.test_adequacy_margin_loop import (
    DRAWS,
    SEED,
    _Stubs,
    _install_stubs,
    _poll,
    _setup,
    _start,
)


def test_rejected_final_margin_apply_reverts_only_its_setting_and_marks_stale(
    client, install_network, session_ctx, monkeypatch
):
    import services.solver_service as solver_mod

    stubs = _Stubs(lole_fn=lambda margin: 0.2)
    _install_stubs(monkeypatch, stubs)
    _setup(client, install_network, reserve_margin=0.10)
    base = client.get("/api/simulation/solver_config").json()
    ctx = session_ctx(client)
    network = ctx.network
    network.meta["test_live_plan"] = "prior"
    calls = []

    def fail_final(cfg, network, lock, *args, **kwargs):
        calls.append(cfg.reserve_margin)
        # The solve changes live dispatch before returning a rejected status.
        # A concurrent config PUT changes another field during that window.
        network.meta["test_live_plan"] = "partial final plan"
        with ctx.solver_state_lock:
            from dataclasses import replace

            ctx.solver_state["solver_config"] = replace(
                ctx.solver_state["solver_config"], voll=7777.0
            )
        return "error", "validation_failed"

    monkeypatch.setattr(solver_mod, "run_simulation", fail_final)
    _start(client, draws=DRAWS, seed=SEED, max_solves=2, restore="final")
    body = _poll(client)

    assert body["status"] == "failed", body
    assert body["final"] is None, body
    assert body["nearest"] is None, body
    assert body["confident"] is False, body
    assert body["base_restored"] is False, body
    assert len(calls) == 1
    assert calls[0] == pytest.approx(
        max(row["lever_value"] for row in body["iterations"])
    )
    assert stubs.restore_cfgs == []
    current = client.get("/api/simulation/solver_config").json()
    assert current["reserve_margin"] == pytest.approx(base["reserve_margin"])
    assert current["voll"] == pytest.approx(7777.0)
    assert network.meta["test_live_plan"] == "partial final plan"
    assert body["verdict"] == "The last calculation failed, results are out of date."


def test_successful_final_margin_apply_keeps_certified_plan(
    client, install_network, monkeypatch
):
    stubs = _Stubs(lole_fn=lambda margin: 0.2)
    _install_stubs(monkeypatch, stubs)
    _setup(client, install_network, reserve_margin=0.10)

    _start(client, draws=DRAWS, seed=SEED, max_solves=2, restore="final")
    body = _poll(client)

    assert body["status"] == "met", body
    assert body["base_restored"] is True, body
    assert len(stubs.restore_cfgs) == 1
    assert stubs.restore_cfgs[0].reserve_margin == pytest.approx(body["lever_star"])
    current = client.get("/api/simulation/solver_config").json()
    assert current["reserve_margin"] == pytest.approx(body["lever_star"])


def test_concurrent_margin_change_is_not_overwritten_after_final_failure(
    client, install_network, session_ctx, monkeypatch
):
    import services.solver_service as solver_mod

    stubs = _Stubs(lole_fn=lambda margin: 0.2)
    _install_stubs(monkeypatch, stubs)
    _setup(client, install_network, reserve_margin=0.10)
    ctx = session_ctx(client)
    network = ctx.network
    network.meta["test_live_plan"] = "prior"
    calls = []

    def fail_final_after_user_margin_edit(cfg, live, lock, *args, **kwargs):
        calls.append(cfg.reserve_margin)
        live.meta["test_live_plan"] = "partial final plan"
        with ctx.solver_state_lock:
            from dataclasses import replace

            ctx.solver_state["solver_config"] = replace(
                ctx.solver_state["solver_config"], reserve_margin=0.25
            )
        return "error", "validation_failed"

    monkeypatch.setattr(solver_mod, "run_simulation", fail_final_after_user_margin_edit)
    _start(client, draws=DRAWS, seed=SEED, max_solves=2, restore="final")
    body = _poll(client)

    assert body["status"] == "failed", body
    assert body["confident"] is False, body
    assert body["final"] is None, body
    assert body["base_restored"] is False, body
    assert len(calls) == 1
    assert network.meta["test_live_plan"] == "partial final plan"
    current = client.get("/api/simulation/solver_config").json()
    assert current["reserve_margin"] == pytest.approx(0.25)
    assert body["verdict"] == "The last calculation failed, results are out of date."


def _task(loop):
    return {
        "run": {
            "stage": "result_gate",
            "profile": "eh_microgrid@1",
            "status": "running",
            "stages": {"result_gate": {"status": "active", "attempts": 1}},
        },
        "steps": [
            {
                "id": "result_gate.1",
                "tool": "run_coupling_loop",
                "engine": "eh.adequacy.lole",
                "status": "completed",
                "result": {"loop": loop},
            }
        ],
    }


def test_plateau_creates_one_margin_attempt_with_final_restore(tmp_path):
    task = _task({"guided_plateau": True, "applied": True})
    path = tmp_path / "task.json"
    path.write_text(json.dumps(task))
    gate = {
        "verdict": "fail",
        "rules": [
            {
                "rule": "eh.adequacy.lole",
                "severity": "block",
                "verdict": "fail",
                "facts": [{}],
            }
        ],
    }
    assert run_loops.after_failed_result(
        path, task, gate, run_profiles.resolve("eh_microgrid@1")
    )
    step = task["steps"][1]
    assert step["tool"] == "run_margin_loop"
    assert step["args"]["restore"] == "final"
    assert task["run"]["guided_margin_attempted"] is True
    assert task["steps"][0]["superseded"] is True


def test_non_plateau_miss_still_ends_normally(tmp_path):
    task = _task({"iterations": [{"plateau": False, "ens_mwh": 0.0}]})
    path = tmp_path / "task.json"
    path.write_text(json.dumps(task))
    gate = {
        "verdict": "fail",
        "rules": [
            {
                "rule": "eh.adequacy.lole",
                "severity": "block",
                "verdict": "fail",
                "facts": [{}],
            }
        ],
    }
    assert not run_loops.after_failed_result(
        path, task, gate, run_profiles.resolve("eh_microgrid@1")
    )


def test_margin_result_uses_its_own_range_and_cost_and_undecided_never_passes():
    task = {
        "steps": [
            {
                "id": "result_gate.2",
                "engine": "eh.adequacy.lole",
                "guided_margin": True,
                "status": "completed",
                "result": {
                    "loop": {
                        "status": "unreachable",
                        "target_lole_h": 3.0,
                        "range_h": [1.95, 4.2],
                        "guided_trial_cost_eur": 1234.0,
                    }
                },
            }
        ]
    }
    reading = run_gates._loop_converged(
        run_gates.Env(task, None, None, None), {"id": "eh.adequacy.lole"}
    )
    assert isinstance(reading, run_gates.Looped) and reading.value is False
    assert "goal is 3 h" in reading.record["feeders_share"]
    assert "€1,234" in reading.record["feeders_share"]


def test_only_microgrid_grants_the_margin_fallback_final_restore():
    margin = {"tool": "run_margin_loop", "restore": "final"}
    for ref in ("eh_microgrid@1", "eh_microgrid_staged@1"):
        profile = run_profiles.resolve(ref)
        assert margin in profile["envelope"]["runs"]
        assert (
            run_loops.engine_rules(profile)[0]["engine"]["tool"] == "run_coupling_loop"
        )
    assert margin not in run_profiles.resolve("eh_h2_hub@1")["envelope"]["runs"]


def test_guided_final_failure_marks_results_out_of_date_and_stops(tmp_path):
    task = _task(
        {
            "status": "failed",
            "restore": "final",
            "base_restored": False,
            "base_restore_status": "validation_failed",
            "applied": False,
            "target_lole_h": 3.0,
        }
    )
    step = task["steps"][0]
    step.update(tool="run_margin_loop", guided_margin=True)
    task["run"]["guided_margin_attempted"] = True
    profile = run_profiles.resolve("eh_microgrid@1")
    reading = run_gates._loop_converged(
        run_gates.Env(task, None, None, None), {"id": "eh.adequacy.lole"}
    )
    assert isinstance(reading, run_gates.NoEvidence)
    assert reading.value == "guided_margin_out_of_date"
    assert "goal was not met" in reading.reason
    assert "results are out of date" in reading.reason
    assert "failed validation" in reading.reason
    gate = {
        "verdict": "fail",
        "rules": [
            {
                "rule": "eh.adequacy.lole",
                "severity": "block",
                "verdict": "fail",
                "facts": [{"value": reading.value}],
            }
        ],
    }
    assert not run_loops.after_failed_result(
        tmp_path / "task.json", task, gate, profile
    )
    assert task["run"]["stages"]["result_gate"]["reason"] == reading.value
    assert len(task["steps"]) == 1


def test_guided_cannot_keep_a_met_private_result_without_final_calculation():
    task = _task(
        {
            "status": "met",
            "restore": "final",
            "base_restored": True,
            "base_restore_status": "withheld (network edited during the run)",
            "target_lole_h": 3.0,
            "applied": True,
        }
    )
    task["steps"][0].update(tool="run_margin_loop", guided_margin=True)
    reading = run_gates._loop_converged(
        run_gates.Env(task, None, None, None), {"id": "eh.adequacy.lole"}
    )
    assert isinstance(reading, run_gates.NoEvidence)
    assert reading.value == "guided_margin_not_applied"


def test_guided_plateau_evidence_survives_matching_engine_settlement(
    tmp_path, monkeypatch
):
    task = _task({})
    task["task_id"] = "run"
    task["run"]["runner"] = {"lease_owner": "owner"}
    step = task["steps"][0]
    step.update(status="waiting", attempt_id="attempt", job={"study": "coupling_loop"})
    task_dir = tmp_path / "assistant_tasks"
    task_dir.mkdir()
    path = task_dir / "task.json"
    path.write_text(json.dumps(task))
    record = {
        "status": "unreachable",
        "target_lole_h": 3.0,
        "iterations": [
            {
                "plateau": True,
                "ens_mwh": 0,
                "mc": {"lole_hours": 5.0, "goal": {"verdict": "miss"}},
            }
        ],
    }
    captured = []
    monkeypatch.setattr(continuation, "engine_record", lambda *_: ("ended", record))
    monkeypatch.setattr(run_loops, "engine_applied", lambda *_: True)
    monkeypatch.setattr(
        assistant_tasks,
        "settle_engine",
        lambda _path, _ticket, loop, _state: captured.append(loop),
    )
    ctx = SimpleNamespace(mutation_lock=threading.Lock())
    ticket = ("run", step["id"], "attempt")
    assert continuation.settle_engine(path, ticket, instance="old", ctx=ctx) is None
    assert (
        continuation.settle_engine(
            path, ("run", step["id"], "old"), instance="owner", ctx=ctx
        )
        is None
    )
    assert (
        continuation.settle_engine(path, ticket, instance="owner", ctx=ctx) == "ended"
    )
    assert len(captured) == 1
    assert captured[0]["guided_plateau"] is True
    assert "iterations" not in captured[0]


def test_guided_settlement_discloses_measured_addition_and_cost(tmp_path, monkeypatch):
    task = _task({})
    task["task_id"] = "run"
    task["run"]["runner"] = {"lease_owner": "owner"}
    step = task["steps"][0]
    step.update(
        tool="run_margin_loop",
        guided_margin=True,
        status="waiting",
        attempt_id="attempt",
        job={
            "study": "margin_loop",
            "guided_capacity_before": {"Generator": {"Island diesel": 6.0}},
            "guided_cost_before": 1200.0,
        },
    )
    task_dir = tmp_path / "assistant_tasks"
    task_dir.mkdir()
    path = task_dir / "task.json"
    path.write_text(json.dumps(task))
    record = {
        "status": "met",
        "target_lole_h": 3.0,
        "restore": "final",
        "base_restored": True,
        "base_restore_status": "optimal",
        "final": {"cost_eur": 1350.0},
    }
    captured = []
    monkeypatch.setattr(continuation, "engine_record", lambda *_: ("ended", record))
    monkeypatch.setattr(run_loops, "engine_applied", lambda *_: True)
    monkeypatch.setattr(
        assistant_tasks,
        "settle_engine",
        lambda _path, _ticket, loop, _state: captured.append(loop),
    )
    ctx = SimpleNamespace(
        mutation_lock=threading.Lock(),
        network=SimpleNamespace(
            generators=pd.DataFrame({"p_nom_opt": [8.0]}, index=["Island diesel"])
        ),
    )
    assert (
        continuation.settle_engine(
            path, ("run", step["id"], "attempt"), instance="owner", ctx=ctx
        )
        == "ended"
    )
    step.update(status="completed", result={"loop": captured[0]})
    reading = run_gates._loop_converged(
        run_gates.Env(task, None, None, None), {"id": "eh.adequacy.lole"}
    )
    assert reading.value is True
    assert "Island diesel" in reading.record["guided_result_note"]
    assert "2 MW" in reading.record["guided_result_note"]
    assert (
        "€150 more than the tightening attempt" in reading.record["guided_result_note"]
    )


@pytest.mark.parametrize(
    ("recheck", "grant_change", "blocked"),
    [
        (True, None, False),
        (True, "revoked", True),
        (True, "replaced", True),
        (True, "expired", True),
        (True, "suspended", True),
        (True, "missing", True),
        (False, "revoked", False),
    ],
)
def test_guided_eh_recheck_requires_original_live_grant_at_begin_step(
    tmp_path, monkeypatch, recheck, grant_change, blocked
):
    from harness import run_eh
    from services import run_envelope

    args = {"budget_solves": 3}
    card = {"title": "Energy Hub study"}
    step = {
        "id": "result_gate.2",
        "tool": run_eh.TOOL,
        "status": "pending",
        "args": args,
        "card": card,
    }
    if recheck:
        step.update(guided_native_recheck=True, guided_recheck_grant_id="original")
    task = _task({})
    task.update(task_id="run", status="running")
    task["steps"].append(step)
    path = tmp_path / "task.json"
    path.write_text(json.dumps(task))
    session = SimpleNamespace(task_id="run", session_id="session")
    audit = [{"event": "granted"}]
    if grant_change == "suspended":
        audit.append({"event": "refused", "reason": "drift"})
    envelope = {
        "id": "replacement" if grant_change == "replaced" else "original",
        "state": "revoked" if grant_change == "revoked" else "granted",
        "audit": audit,
        "expires_at": run_envelope._iso(100 if grant_change == "expired" else 200),
    }
    admitted = []
    monkeypatch.setattr(
        assistant_tasks, "_read", lambda _: (path, json.loads(path.read_text()))
    )
    monkeypatch.setattr(assistant_tasks, "_stale", lambda *_: False)
    monkeypatch.setattr(
        run_envelope, "_load", lambda _: None if grant_change == "missing" else envelope
    )
    monkeypatch.setattr(run_envelope, "_now", lambda: 100)
    monkeypatch.setattr(run_eh, "admit", lambda *_: admitted.append(True))
    token = assistant_tasks.RUN_CONTEXT.set(SimpleNamespace())
    try:
        if blocked:
            with pytest.raises(HTTPException) as refusal:
                assistant_tasks.begin_step(session, run_eh.TOOL, args)
            assert refusal.value.detail["error_kind"] == "envelope_pickup_refused"
            assert not admitted
            assert json.loads(path.read_text()) == task
        else:
            ticket = assistant_tasks.begin_step(session, run_eh.TOOL, args)
            assert ticket[:2] == ("run", step["id"])
            assert admitted == [True]
            assert json.loads(path.read_text())["steps"][-1]["card"] == card
    finally:
        assistant_tasks.RUN_CONTEXT.reset(token)


@pytest.mark.parametrize(
    ("refusal", "replaced"), [(None, False), ((4, 2), False), (None, True)]
)
def test_guided_margin_rechecks_stale_native_receipts_once(
    tmp_path, monkeypatch, refusal, replaced
):
    from harness import run_eh
    from services import run_actions, run_envelope

    task = _task({"status": "met", "applied": True, "network_revision": 2})
    task["run"]["guided_margin_attempted"] = True
    task["run"]["stages"]["input_gate"] = {
        "status": "passed", "gate": {"fingerprint": "initial-plan"}
    }
    task["steps"][0].update(tool="run_margin_loop", guided_margin=True)
    study = {
        "id": "solve.2",
        "tool": run_eh.TOOL,
        "status": "completed",
        "attempt_id": "study-attempt",
        "args": {"budget_solves": 3},
        "card": {"title": "Energy Hub study"},
        "frozen": {"contingencies": {"count": 1}},
        "result": {"network_revision": 1},
    }
    survival = {
        "id": "solve.3",
        "tool": run_actions.MG_SURVIVAL,
        "native": run_actions.KIND,
        "status": "completed",
        "args": {"frozen": run_actions.MG_KIND},
        "frozen": {"solves": 1},
        "result": {"network_revision": 1},
    }
    task["steps"][:0] = [study, survival]
    gate = {
        "verdict": "fail",
        "fingerprint": "accepted-plan",
        "rules": [
            {
                "rule": "eh.adequacy.lole",
                "severity": "block",
                "verdict": "pass",
                "facts": [{"value": True}],
            },
            {
                "rule": "mg.island.survival",
                "severity": "block",
                "verdict": "not_evaluated",
                "facts": [{"value": "edited"}],
            },
            {
                "rule": "mg.island.critical_served",
                "severity": "block",
                "verdict": "not_evaluated",
                "facts": [{"value": "inputs_changed"}],
            },
        ],
    }
    path = tmp_path / "task.json"
    path.write_text(json.dumps(task))
    checked = []

    def available(_path, steps):
        checked.append([step["tool"] for step in steps])
        return refusal

    monkeypatch.setattr(run_eh, "pass_short", available)
    audit = [
        {"event": "granted"},
        {"event": run_eh.STUDY, "call_id": study["attempt_id"]},
    ]
    if replaced:
        audit.append({"event": "granted"})
    envelope = {
        "id": "replacement" if replaced else "original",
        "state": "granted",
        "audit": audit,
        "expires_at": run_envelope._iso(200),
    }
    monkeypatch.setattr(run_envelope, "_load", lambda _: envelope)
    monkeypatch.setattr(run_envelope, "_now", lambda: 100)
    profile = run_profiles.resolve("eh_microgrid@1")
    started = run_loops.after_failed_result(path, task, gate, profile)
    if replaced:
        assert not started
        assert not checked
        assert len(task["steps"]) == 3
        return
    assert checked == [[run_eh.TOOL, run_actions.MG_SURVIVAL]]
    assert (
        study["result"]["network_revision"]
        == survival["result"]["network_revision"]
        == 1
    )
    if refusal:
        assert not started
        assert len(task["steps"]) == 3
        assert task["run"]["stages"]["result_gate"]["refused"]["need"] == 4
        return
    assert started
    assert not assistant_tasks._inputs_moved(task, "accepted-plan")
    assert assistant_tasks._inputs_moved(task, "unrelated-edit")
    fresh = task["steps"][3:]
    assert [step["id"] for step in fresh] == ["result_gate.2", "result_gate.3"]
    assert fresh[0]["guided_recheck_grant_id"] == "original"
    assert fresh[0]["card"] == study["card"]
    assert run_actions.stage_of(fresh[1]) == "result_gate"
    assert run_actions.stage_of(survival) == "solve"
    assert all(step["status"] == "pending" and "result" not in step for step in fresh)
    assert not run_loops.after_failed_result(path, task, gate, profile)
    assert len(task["steps"]) == 5

    # After the EH card is completed, only the native read remains. Its
    # accepted-plan check must still catch edits before it starts.
    fresh[0]["status"] = "completed"
    assert not assistant_tasks._inputs_moved(task, "accepted-plan")
    assert assistant_tasks._inputs_moved(task, "unrelated-edit")
    assert assistant_tasks._inputs_moved(task, None)


def test_guided_report_uses_the_passed_result_fingerprint():
    task = _task({"status": "met", "applied": True})
    run = task["run"]
    run.update(stage="report", guided_native_recheck=True)
    run["stages"].update(
        input_gate={"status": "passed", "gate": {"fingerprint": "initial-plan"}},
        result_gate={"status": "passed", "gate": {"fingerprint": "accepted-plan"}},
    )
    task["steps"].append(
        {"id": "report.1", "tool": "generate_report", "native": "report", "status": "pending"}
    )

    assert not assistant_tasks._inputs_moved(task, "accepted-plan")
    assert assistant_tasks._inputs_moved(task, "unrelated-edit")
    assert assistant_tasks._inputs_moved(task, None)

    run.pop("guided_native_recheck")
    assert assistant_tasks._inputs_moved(task, "accepted-plan")
