"""Live-voice 24 PR-B: commercial experiment cases through the carded IC sensitivity step.

A commercial plan of one case with one `commercial.sensitivity.<driver>` change
(value_type enum, low/high) prepares against the saved project and its current
investment case, advances to exactly `run_investment_sensitivity_step`, then the
bounded `wait_for_job`, and reads completed only when the step's run evidence is
intact and binds the preflight's digests (GK B (109) C8). The panel's guards are
the seam (`routers.results._ics_base`); the run queue is PR-A's fake.
"""

# ruff: noqa: F811 -- Imported pytest fixtures are used as test arguments.

import json
import threading
import uuid

import pytest
from fastapi import HTTPException

from harness import experiment_comparison as comparison
from harness import experiment_execution as engine
from services import chat_tools
from services import experiments as ex
from services import ic_sensitivity as ics
from services import run_evidence as RE
from services.chat_service import ChatSession
from tests.test_experiments_commercial import snapshot
from tests.test_ic_sensitivity_step import _Queue
from tests.test_workflow_tools import baseline  # noqa: F401

TOOL = "run_investment_sensitivity_step"
FP = "a" * 64


def step(driver="capex", value="high", value_type="enum", **extra):
    return {
        "path": "commercial.sensitivity." + driver,
        "value_type": value_type,
        "value": value,
        **extra,
    }


def refused(kind, call, *args, **kwargs):
    with pytest.raises(HTTPException) as error:
        call(*args, **kwargs)
    assert error.value.detail["error_kind"] == kind, error.value.detail
    return error.value.detail


@pytest.fixture
def commercial(baseline, monkeypatch):
    """The panel's guards pass on `state["base"]` (or raise `state["refuse"]`); the queue is a fake whose
    jobs the solve-queue ACL read sees."""
    from routers import results as R
    from routers import solve_queue as sq_router
    from services import project_registry
    from services import solve_queue as sq

    ctx, project_id, root = baseline
    state = {
        "base": {
            "assumptions_hash": "h0",
            "fingerprint": FP,
            "npv": 100.0,
            "irr": 0.08,
            "currency": "EUR",
            "campus_digest": None,
            "owner": "IPP",
            "growth_flags": [],
        },
        "refuse": None,
    }

    def base():
        if state["refuse"]:
            raise HTTPException(
                409, {"error_kind": state["refuse"], "message": "refused"}
            )
        return ctx, dict(state["base"])

    q = _Queue()
    with chat_tools._acting() as (_db, _user):
        key = project_registry.registry_key(
            project_registry.resolve_project(_db, _user, project_id)
        )
    q.list_jobs = lambda: [
        {"id": str(j.id), "status": j.status, "kind": j.kind, "project_key": key}
        for j in q.jobs
    ]
    q._lock = threading.RLock()
    q._jobs = {}
    enqueue = q.enqueue_unique

    def enqueue_unique(
        *args, **kwargs
    ):  # the queue's in-memory job, with its spec (P5)
        job, created = enqueue(*args, **kwargs)
        q._jobs[job.id] = job
        return job, created

    q.enqueue_unique = enqueue_unique
    keys = {}

    def visible(_db, _user, job_id):
        job = next((j for j in q.jobs if str(j.id) == str(job_id)), None)
        if job is None:
            raise HTTPException(404, {"error_kind": "job_not_found"})
        return {
            "id": str(job.id),
            "status": job.status,
            "kind": job.kind,
            "project_key": keys.get(job.id, key),
        }

    monkeypatch.setattr(R, "_ics_base", base)
    monkeypatch.setattr(sq, "solve_queue", q)
    monkeypatch.setattr(sq_router, "_visible_job_or_404", visible)
    return type(
        "Env",
        (),
        dict(ctx=ctx, project_id=project_id, root=root, state=state, q=q, keys=keys),
    )


def plan(cases=None, request_id="c", **kwargs):
    return ex.start_experiment(
        title="Commercial step",
        request_id=request_id,
        domain="commercial",
        cases=cases or [{"id": "capex", "changes": [step()]}],
        **kwargs,
    )


def prepared(change=None, request_id="c"):
    eid = plan([{"id": "capex", "changes": [change or step()]}], request_id=request_id)[
        "experiment_id"
    ]
    return ex.prepare_experiment(eid)["experiment_id"]


def arm(eid, session=None):
    session = session or ChatSession()
    chat_tools.set_chat_session(session)
    return session, engine.advance_experiment(eid)


def submit(session, call, bound="card"):
    """The loop's approve path: the card's binding, then the engine's ordinary invoke under it."""
    bound = ics.card(call["args"]) if bound == "card" else bound
    with ics.card_scope(bound):
        return engine.invoke(
            session, call["tool"], call["args"], chat_tools.DISPATCHERS[call["tool"]]
        )


def finish(env, job, monkeypatch, npv=90.0, irr=0.07, assumptions_hash="h1", **kept):
    monkeypatch.setattr(
        ics,
        "evaluate",
        lambda *a, **k: {
            "npv": npv,
            "irr": irr,
            "flags": [],
            "assets": ["pv"],
            "assumptions_hash": assumptions_hash,
            **kept,
        },
    )
    outcome = ics.run_queued(job, threading.Event())
    job.status = {"completed": "completed", "aborted": "aborted"}.get(outcome, "failed")
    return outcome


def ledger(env, eid):
    return json.loads((env.root / "experiment_execution" / (eid + ".json")).read_text())


def completed_case(
    env, monkeypatch, driver="capex", value="high", request_id="c", npv=90.0, **kept
):
    eid = prepared(step(driver, value), request_id=request_id)
    session, state = arm(eid)
    submit(session, state["next_call"])
    finish(env, env.q.jobs[-1], monkeypatch, npv=npv, **kept)
    return eid, engine.refresh_experiment(eid)


# ── the plan: one supported shape, typed refusals inside it ────────────────


def test_the_supported_shape_reads_supported():
    cases = [{"id": "c", "changes": [step()]}]
    assert ex.commercial_step(cases) == step()
    assert ex.unsupported_reason("commercial", cases) is None
    assert ex.commercial_key(cases) == "capex:high"


@pytest.mark.parametrize(
    "change, kind",
    [
        (step("wind_speed"), "experiment_commercial_unknown_driver"),
        (step(value_type="number", value=0.3), "experiment_commercial_numeric_step"),
        (step(value_type="string", value="high"), "experiment_commercial_numeric_step"),
        (step(value="middle"), "experiment_commercial_unknown_side"),
        (
            step("Capex"),
            "experiment_commercial_unknown_driver",
        ),  # drivers are case-sensitive keys
        (
            {**step(), "path": "commercial.sensitivity.0"},
            "experiment_commercial_unknown_driver",
        ),
    ],
)
def test_a_bad_step_refuses_with_its_own_kind_before_anything_is_written(
    commercial, change, kind
):
    before = snapshot(commercial.root)
    refused(kind, plan, [{"id": "c", "changes": [change]}])
    assert snapshot(commercial.root) == before


def test_a_recorded_run_baseline_refuses_at_prepare(commercial):
    eid = plan(baseline_run_id="q-" + "0" * 32)["experiment_id"]
    refused("experiment_baseline_unavailable", ex.prepare_experiment, eid)
    assert ex.get_experiment(eid)["preflight"] == {"status": "not_prepared"}


# ── prepare: the panel's guards, the frozen digests ────────────────────────


@pytest.mark.parametrize(
    "kind",
    [
        "ic_sensitivity_unsaved",
        "ic_sensitivity_network_busy",
        "ic_sensitivity_case_stale",
        "ic_sensitivity_campus_unsupported",
        "ic_sensitivity_no_case",
    ],
)
def test_a_guard_refuses_prepare_with_its_own_kind(commercial, kind):
    eid = plan()["experiment_id"]
    commercial.state["refuse"] = kind
    refused(kind, ex.prepare_experiment, eid)
    assert ex.get_experiment(eid)["preflight"] == {"status": "not_prepared"}


def test_prepare_binds_the_saved_fingerprint_and_the_base_assumptions_hash(commercial):
    before = snapshot(commercial.root)
    view = ex.get_experiment(prepared())
    preflight = view["preflight"]
    assert preflight["status"] == "validated"
    assert preflight["input_fingerprint"] == preflight["exact_input_fingerprint"] == FP
    assert preflight["baseline"] == {
        "kind": "investment_case",
        "input_fingerprint": FP,
        "assumptions_hash": "h0",
    }
    assert not commercial.q.jobs
    changed = {
        k
        for k in set(before) | set(snapshot(commercial.root))
        if before.get(k) != snapshot(commercial.root).get(k)
    }
    assert all(
        k.startswith("experiments/") or k.startswith("experiments\\") for k in changed
    ), changed


@pytest.mark.parametrize(
    "field, value", [("assumptions_hash", "h-edited"), ("fingerprint", "b" * 64)]
)
def test_a_changed_input_after_prepare_makes_it_stale_and_refuses_advance(
    commercial, field, value
):
    eid = prepared()
    commercial.state["base"][field] = value
    assert ex.get_experiment(eid)["preflight"] == {"status": "stale"}
    refused("experiment_preflight_required", arm, eid)
    assert not (commercial.root / "experiment_execution" / (eid + ".json")).exists()
    assert ex.get_experiment(eid)["execution_available"] is False


@pytest.mark.parametrize(
    "kind",
    [
        "ic_sensitivity_unsaved",
        "ic_sensitivity_no_case",
        "ic_sensitivity_case_stale",
        "ic_sensitivity_campus_unsupported",
    ],
)
def test_a_content_guard_refusing_after_prepare_reads_stale(commercial, kind):
    eid = prepared()
    commercial.state["refuse"] = kind
    assert ex.get_experiment(eid)["preflight"] == {"status": "stale"}
    refused("experiment_preflight_required", arm, eid)


@pytest.mark.parametrize(
    "kind", ["ic_sensitivity_network_busy", "ic_sensitivity_case_running"]
)
def test_a_busy_or_held_binding_reads_could_not_check(commercial, kind):
    eid = prepared()
    commercial.state["refuse"] = kind
    assert ex.get_experiment(eid)["preflight"] == {
        "status": "unchecked",
        "reason": kind,
    }
    refused("experiment_preflight_required", arm, eid)
    commercial.state["refuse"] = None  # once free, the same inputs read current again
    assert ex.get_experiment(eid)["preflight"]["status"] == "validated"


# ── advance: the exact next_call, then the bounded wait ────────────────────


def test_advance_offers_the_step_then_the_bounded_wait(commercial):
    eid = prepared()
    session, state = arm(eid)
    assert state["status"] == "ready" and state["executed"] is False
    assert state["next_call"] == {
        "tool": TOOL,
        "args": {"driver": "capex", "side": "high"},
    }
    assert not commercial.q.jobs
    got = submit(session, state["next_call"])
    assert got["status"] == "queued" and len(commercial.q.jobs) == 1
    assert isinstance(
        commercial.q.jobs[0].enqueued_by_user_id, uuid.UUID
    )  # the queue's column type
    state = engine.advance_experiment(eid)
    assert (
        state["status"] == "submitted"
        and state["job_id"] == got["job_id"]
        and state["run_id"] == got["run_id"]
    )
    assert state["next_call"]["tool"] == "wait_for_job"
    assert state["next_call"]["args"]["job_id"] == got["job_id"]
    assert 0 <= state["next_call"]["args"]["timeout_seconds"] <= 20


def test_a_different_step_than_the_next_call_is_refused(commercial):
    eid = prepared()
    session, _ = arm(eid)
    call = {"tool": TOOL, "args": {"driver": "capex", "side": "low"}}
    refused("experiment_call_mismatch", submit, session, call)
    assert not commercial.q.jobs and ledger(commercial, eid)["status"] == "ready"


def test_no_card_queues_nothing_and_leaves_the_case_ready(commercial):
    eid = prepared()
    session, state = arm(eid)
    refused(
        "sensitivity_step_card_required",
        submit,
        session,
        state["next_call"],
        bound=None,
    )
    assert not commercial.q.jobs
    data = ledger(commercial, eid)
    assert (
        data["status"] == "uncertain" and data["job_id"] is None
    )  # reserved, never replayed
    refused("experiment_effect_already_reserved", submit, session, state["next_call"])
    assert not commercial.q.jobs


def test_a_declined_card_through_the_loop_queues_nothing(commercial):
    from harness import loop

    eid = prepared()
    session, state = arm(eid)
    frames, collector = [], []
    call = {"id": uuid.uuid4().hex, "name": TOOL, "input": state["next_call"]["args"]}
    try:
        for event, data in loop._dispatch_real_tool_call(session, call, collector):
            frames.append(event)
            if event == "tool_pending_confirmation":
                session.record_decision(data["confirmation_token"], "deny")
    finally:
        chat_tools.set_chat_session(None)
    assert "tool_pending_confirmation" in frames
    assert not commercial.q.jobs and ledger(commercial, eid)["status"] == "ready"


def test_an_approved_card_through_the_loop_queues_the_tracked_step(commercial):
    from harness import loop

    eid = prepared()
    session, state = arm(eid)
    collector = []
    call = {"id": uuid.uuid4().hex, "name": TOOL, "input": state["next_call"]["args"]}
    try:
        for event, data in loop._dispatch_real_tool_call(session, call, collector):
            if event == "tool_pending_confirmation":
                session.record_decision(data["confirmation_token"], "approve")
    finally:
        chat_tools.set_chat_session(None)
    assert len(commercial.q.jobs) == 1
    data = ledger(commercial, eid)
    assert data["status"] == "submitted" and data["job_id"] == str(
        commercial.q.jobs[0].id
    )


def test_a_stale_input_between_advance_and_submit_queues_nothing(commercial):
    eid = prepared()
    session, state = arm(eid)
    bound = ics.card(state["next_call"]["args"])
    commercial.state["base"]["assumptions_hash"] = "h-edited"
    with ics.card_scope(bound):
        refused(
            "experiment_context_changed",
            engine.invoke,
            session,
            TOOL,
            state["next_call"]["args"],
            chat_tools.DISPATCHERS[TOOL],
        )
    assert not commercial.q.jobs and ledger(commercial, eid)["status"] == "ready"


def test_a_repeated_advance_cannot_resubmit(commercial):
    eid = prepared()
    session, state = arm(eid)
    submit(session, state["next_call"])
    again = engine.advance_experiment(eid)
    assert again["next_call"]["tool"] == "wait_for_job"
    refused("experiment_effect_already_reserved", submit, session, state["next_call"])
    assert len(commercial.q.jobs) == 1


def test_a_handler_failure_reads_uncertain_and_is_never_retried(commercial):
    eid = prepared()
    session, state = arm(eid)

    def boom(**_args):
        raise RuntimeError("lost")

    with ics.card_scope(ics.card(state["next_call"]["args"])):
        with pytest.raises(RuntimeError):
            engine.invoke(session, TOOL, state["next_call"]["args"], boom)
    view = engine.refresh_experiment(eid)
    assert view["status"] == "uncertain" and "next_call" not in view
    refused("experiment_effect_already_reserved", submit, session, state["next_call"])


def test_a_network_bound_chat_runs_the_step_as_an_ordinary_call(commercial):
    session = ChatSession()
    session.experiment_id = None
    got = submit(session, {"tool": TOOL, "args": {"driver": "opex", "side": "low"}})
    assert got["status"] == "queued"


def test_cancel_stops_advancement_not_the_job(commercial):
    eid = prepared()
    session, state = arm(eid)
    submit(session, state["next_call"])
    view = engine.cancel_experiment(eid)
    assert view["cancelled"] is True and "next_call" not in view
    assert commercial.q.jobs[0].status == "queued"


def test_reconcile_refuses_a_commercial_case(commercial):
    from harness.experiment_reconciliation import reconcile_experiment

    eid = prepared()
    arm(eid)
    refused("experiment_adapter_unavailable", reconcile_experiment, eid, "0" * 64)


# ── completion: only intact evidence matching the frozen preflight (C8) ────


def test_a_finished_step_completes_with_its_evidence(commercial, monkeypatch):
    before = (commercial.root / "network.nc").read_bytes()
    eid, view = completed_case(commercial, monkeypatch)
    assert view["status"] == "completed" and view["result_available"] is True
    assert view["npv"] == 90.0 and view["irr"] == 0.07 and view["currency"] == "EUR"
    assert (
        view["evidence_kind"] == "ic_sensitivity_step"
        and view["metric_basis"] == "absolute"
    )
    assert view["run_id"].startswith("ics-") and "next_call" not in view
    run = RE._load_run(commercial.root, commercial.project_id, view["run_id"])
    assert (
        run["kind"] == "ic_sensitivity_step"
        and ex._digest(run) == view["evidence_sha256"]
    )
    detail = ex.get_experiment(eid)
    assert (
        detail["status"] == "completed"
        and detail["cases"][0]["run_id"] == view["run_id"]
    )
    assert (commercial.root / "network.nc").read_bytes() == before


def _tamper(env, run_id, **fields):
    """Rewrite the step section and its manifest reference, as a later writer could."""
    import hashlib

    section = env.root / "run_evidence" / run_id / "sections" / "step.json"
    body = {**json.loads(section.read_text()), **fields}
    blob = json.dumps(body).encode()
    section.write_bytes(blob)
    manifest_path = env.root / "run_evidence" / run_id / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["sections"]["step"] = {
        "sha256": hashlib.sha256(blob).hexdigest(),
        "bytes": len(blob),
    }
    manifest_path.write_text(json.dumps(manifest))


SECTION_TAMPERS = {
    "key": {"key": "capex:low"},
    "driver": {"driver": "opex"},
    "side": {"side": "low"},
    "step": {"step": 0.3},
    "basis": {"basis": "incremental"},
    "base_case": {"base_case": True},
    "base_assumptions_hash": {"base_assumptions_hash": "h-other"},
    "input_fingerprint": {"input_fingerprint": "b" * 64},
}


@pytest.mark.parametrize("name", SECTION_TAMPERS)
def test_a_step_section_that_does_not_bind_the_preflight_never_completes(
    commercial, monkeypatch, name
):
    eid = prepared()
    session, state = arm(eid)
    got = submit(session, state["next_call"])
    finish(commercial, commercial.q.jobs[0], monkeypatch)
    _tamper(commercial, got["run_id"], **SECTION_TAMPERS[name])
    view = engine.refresh_experiment(eid)
    assert (
        view["status"] == "unavailable"
        and view["last_error"] == "experiment_evidence_mismatch"
    )
    assert "npv" not in view and view["result_available"] is False


def _tamper_manifest(env, run_id, change):
    path = env.root / "run_evidence" / run_id / "manifest.json"
    manifest = json.loads(path.read_text())
    change(manifest)
    path.write_text(json.dumps(manifest))


MANIFEST_TAMPERS = {
    "status": (lambda m: m.update(status="failed"), "experiment_evidence_unavailable"),
    "kind": (lambda m: m.update(kind="solve_queue"), "experiment_evidence_unavailable"),
    "mode": (lambda m: m.update(mode="capex:low"), "experiment_evidence_unavailable"),
    "actor": (
        lambda m: m.update(actor_id="someone-else"),
        "experiment_evidence_unavailable",
    ),
    "fingerprint": (
        lambda m: m.update(fingerprint="b" * 64),
        "experiment_evidence_mismatch",
    ),
    "npv missing": (lambda m: m["metrics"].pop("npv"), "experiment_evidence_mismatch"),
    "npv nan": (
        lambda m: m["metrics"]["npv"].update(value=float("nan")),
        "experiment_evidence_mismatch",
    ),
    "npv inf": (
        lambda m: m["metrics"]["npv"].update(value=float("inf")),
        "experiment_evidence_mismatch",
    ),
}


@pytest.mark.parametrize("name", MANIFEST_TAMPERS)
def test_a_manifest_that_does_not_bind_the_preflight_never_completes(
    commercial, monkeypatch, name
):
    change, kind = MANIFEST_TAMPERS[name]
    eid = prepared()
    session, state = arm(eid)
    got = submit(session, state["next_call"])
    finish(commercial, commercial.q.jobs[0], monkeypatch)
    _tamper_manifest(commercial, got["run_id"], change)
    view = engine.refresh_experiment(eid)
    assert (
        view["status"] == "unavailable"
        and view["result_available"] is False
        and "npv" not in view
    )
    assert view["last_error"] == kind, view["last_error"]


def test_a_missing_section_is_not_available_evidence(commercial, monkeypatch):
    eid = prepared()
    session, state = arm(eid)
    got = submit(session, state["next_call"])
    finish(commercial, commercial.q.jobs[0], monkeypatch)
    (
        commercial.root / "run_evidence" / got["run_id"] / "sections" / "step.json"
    ).unlink()
    view = engine.refresh_experiment(eid)
    assert (
        view["status"] == "unavailable"
        and view["last_error"] == "experiment_evidence_unavailable"
    )


def test_a_corrupt_section_never_completes(commercial, monkeypatch):
    eid = prepared()
    session, state = arm(eid)
    got = submit(session, state["next_call"])
    finish(commercial, commercial.q.jobs[0], monkeypatch)
    (
        commercial.root / "run_evidence" / got["run_id"] / "sections" / "step.json"
    ).write_text("{}")
    view = engine.refresh_experiment(eid)
    assert (
        view["status"] == "unavailable"
        and view["last_error"] == "experiment_evidence_unavailable"
    )


def test_evidence_changed_after_completion_reads_unavailable(commercial, monkeypatch):
    eid, view = completed_case(commercial, monkeypatch)
    manifest_path = commercial.root / "run_evidence" / view["run_id"] / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["metrics"]["npv"]["value"] = 1.0
    manifest_path.write_text(json.dumps(manifest))
    again = engine.refresh_experiment(eid)
    assert (
        again["status"] == "unavailable"
        and again["last_error"] == "experiment_evidence_changed"
    )


def test_a_completed_job_with_no_evidence_never_completes(commercial):
    eid = prepared()
    session, state = arm(eid)
    submit(session, state["next_call"])
    commercial.q.jobs[
        0
    ].status = "completed"  # the queue says done; no outcome row was published
    view = engine.refresh_experiment(eid)
    assert (
        view["status"] == "unavailable"
        and view["last_error"] == "experiment_evidence_unavailable"
    )


def test_a_job_of_another_kind_never_completes(commercial, monkeypatch):
    eid = prepared()
    session, state = arm(eid)
    submit(session, state["next_call"])
    finish(commercial, commercial.q.jobs[0], monkeypatch)
    commercial.q.jobs[0].kind = "solve"
    view = engine.refresh_experiment(eid)
    assert (
        view["status"] == "unavailable"
        and view["last_error"] == "experiment_source_unavailable"
    )


# ── interruption and failure publish no values ─────────────────────────────


def test_an_aborted_step_reads_not_completed_with_no_values(commercial, monkeypatch):
    eid = prepared()
    session, state = arm(eid)
    got = submit(session, state["next_call"])

    def stopped(*_a, **_k):
        raise ics.StepAborted()

    monkeypatch.setattr(ics, "evaluate", stopped)
    assert ics.run_queued(commercial.q.jobs[0], threading.Event()) == "aborted"
    commercial.q.jobs[0].status = "aborted"
    view = engine.refresh_experiment(eid)
    assert view["status"] == "failed" and view["executed"] is None and "npv" not in view
    assert RE._load_run(commercial.root, commercial.project_id, got["run_id"])[
        "metrics"
    ] in (None, {})
    refused("experiment_effect_already_reserved", submit, session, state["next_call"])


def test_two_cases_one_fails_and_the_other_stays_intact(commercial, monkeypatch):
    first, done = completed_case(
        commercial, monkeypatch, "capex", "high", request_id="a"
    )
    second = prepared(step("opex", "low"), request_id="b")
    session, state = arm(second)
    submit(session, state["next_call"])

    def failing(*_a, **_k):
        raise ics.StepStale("the saved project changed")

    monkeypatch.setattr(ics, "evaluate", failing)
    assert ics.run_queued(commercial.q.jobs[-1], threading.Event()) == "failed"
    commercial.q.jobs[-1].status = "failed"
    failed = engine.refresh_experiment(second)
    assert failed["status"] == "failed" and "npv" not in failed
    assert engine.refresh_experiment(first) == done
    report = comparison.compare_experiments(second, first)
    assert report["comparable"] is False and report["status"] == "partial"
    assert "case_unavailable" in report["incomparable_reasons"] and not report["deltas"]


# ── comparison and export: same kind and basis only ────────────────────────


def test_an_irr_keeps_its_note_in_the_case_and_the_comparison(commercial, monkeypatch):
    """IRR-NOTE-1: the note stands beside the IRR wherever the experiment gives it."""
    first, plain = completed_case(commercial, monkeypatch, "capex", "high", "a")
    second, view = completed_case(
        commercial, monkeypatch, "capex", "low", "b", irr_note="Why."
    )
    assert "irr_note" not in plain and view["irr_note"] == "Why."
    # Read again from its ledger, the case still has it.
    assert engine.refresh_experiment(second)["irr_note"] == "Why."
    report = comparison.compare_experiments(second, first)
    assert report["comparable"] is True and report["deltas"]["irr"]
    text = json.dumps(report)
    assert text.count('"irr_note": "Why."') == 1


def test_two_completed_steps_compare_on_their_npv(commercial, monkeypatch):
    first, _ = completed_case(
        commercial, monkeypatch, "capex", "high", request_id="a", npv=90.0
    )
    second, _ = completed_case(
        commercial, monkeypatch, "capex", "low", request_id="b", npv=110.0
    )
    report = comparison.compare_experiments(second, first)
    assert (
        report["comparable"] is True
        and report["protocol"] == "commercial-case-comparison/1"
    )
    assert report["basis"] == {
        "evidence_kind": "ic_sensitivity_step",
        "metric_basis": "absolute",
        "currency": "EUR",
    }
    assert report["deltas"]["npv"]["delta"] == {"value": 20.0, "unit": "EUR"}
    assert report["inputs_differ"] is True
    exported = comparison.export_experiment_comparison(
        second, first, report["comparison_sha256"]
    )
    assert exported["comparable"] is True


def test_a_commercial_step_never_pairs_with_a_network_case(commercial, monkeypatch):
    first, _ = completed_case(commercial, monkeypatch)
    network = ex.start_experiment(
        title="Net",
        request_id="n",
        cases=[
            {
                "id": "cost",
                "changes": [
                    {
                        "path": "Generator.G1.marginal_cost",
                        "value_type": "number",
                        "value": 20,
                    }
                ],
            }
        ],
    )["experiment_id"]
    ex.prepare_experiment(network)
    report = comparison.compare_experiments(first, network)
    assert (
        report["comparable"] is False
        and "comparison_kind_differs" in report["incomparable_reasons"]
    )
    assert report["deltas"] == {}


def test_steps_on_different_prepared_bases_do_not_compare(commercial, monkeypatch):
    first, _ = completed_case(commercial, monkeypatch, request_id="a")
    commercial.state["base"]["assumptions_hash"] = "h-next"
    second, _ = completed_case(commercial, monkeypatch, "opex", "low", request_id="b")
    report = comparison.compare_experiments(second, first)
    assert (
        report["comparable"] is False
        and "baseline_evidence_differs" in report["incomparable_reasons"]
    )
    with pytest.raises(HTTPException):
        comparison.export_experiment_comparison(second, first, "0" * 64)


# ── GK B (111) P1: a path the plan schema refuses never reaches the adapter ─


@pytest.mark.parametrize(
    "path",
    [
        "commercial.sensitivity.capex[0]",
        "commercial..capex",
        "commercial.sensitivity.capex.0x/1",
    ],
)
def test_a_malformed_sensitivity_path_refuses_at_start_writing_nothing(
    commercial, path
):
    before = snapshot(commercial.root)
    refused(
        "invalid_experiment_change",
        plan,
        [{"id": "c", "changes": [{**step(), "path": path}]}],
    )
    assert snapshot(commercial.root) == before


# ── P2: a plan that changed after start is refused again at prepare ────────


def _rewrite_plan(env, eid, change):
    """Rewrite the stored plan's one change (and its plan digest), as an older or edited record would be."""
    path = env.root / "experiments" / (eid + ".json")
    record = json.loads(path.read_text())
    record["cases"][0]["changes"] = [change]
    record["plan_sha256"] = ex._digest(ex._plan(record))
    path.write_text(json.dumps(record))


@pytest.mark.parametrize(
    "change, kind",
    [
        (step("wind_speed"), "experiment_commercial_unknown_driver"),
        (step(value_type="number", value=0.3), "experiment_commercial_numeric_step"),
        (step(value="middle"), "experiment_commercial_unknown_side"),
    ],
)
def test_a_changed_plan_refuses_at_prepare_with_its_own_kind(commercial, change, kind):
    eid = plan()["experiment_id"]
    _rewrite_plan(commercial, eid, change)
    before = snapshot(commercial.root)
    refused(kind, ex.prepare_experiment, eid)
    assert snapshot(commercial.root) == before


# ── P3: effect safety ──────────────────────────────────────────────────────


def test_a_crash_between_the_reservation_and_the_handler_reads_uncertain(
    commercial, monkeypatch
):
    eid = prepared()
    session, state = arm(eid)

    class Crash(BaseException):
        pass

    saved = []
    real_save = ex._save

    def save_then_crash(path, data):
        real_save(path, data)
        if isinstance(data, dict) and data.get("status") == "submitting":
            saved.append(json.loads(path.read_text()))
            raise Crash()  # the process dies right after the reservation is on disk

    with (
        ics.card_scope(ics.card(state["next_call"]["args"])),
        monkeypatch.context() as patched,
    ):
        patched.setattr(ex, "_save", save_then_crash)
        with pytest.raises(Crash):
            engine.invoke(
                session, TOOL, state["next_call"]["args"], chat_tools.DISPATCHERS[TOOL]
            )
    (reserved,) = saved
    assert (
        reserved["attempts"][0]["status"] == "reserved" and reserved["job_id"] is None
    )
    assert not commercial.q.jobs
    # A restart: a new chat, the same ledger. It reads uncertain, never ready, and never resubmits.
    fresh, again = arm(eid, ChatSession())
    assert again["status"] == "uncertain" and "next_call" not in again
    refused("experiment_effect_already_reserved", submit, fresh, state["next_call"])
    assert not commercial.q.jobs


@pytest.mark.parametrize(
    "corrupt",
    [
        lambda d: d.update(
            status="ready",
            attempts=[
                {"id": "0" * 32, "tool": TOOL, "status": "reserved", "started_at": 1.0}
            ],
        ),
        lambda d: d.update(adapter="single-network-case-ledger"),
        lambda d: d.update(key="capex:low"),
        lambda d: d.update(run_id="q-123"),
        lambda d: d.update(status="completed"),
    ],
)
def test_an_unreadable_ledger_is_never_treated_as_ready(commercial, corrupt):
    eid = prepared()
    session, state = arm(eid)
    path = commercial.root / "experiment_execution" / (eid + ".json")
    data = json.loads(path.read_text())
    corrupt(data)
    path.write_text(json.dumps(data))
    refused("experiment_checkpoint_unreadable", engine.advance_experiment, eid)
    refused("experiment_checkpoint_unreadable", engine.refresh_experiment, eid)
    refused("experiment_checkpoint_unreadable", submit, session, state["next_call"])
    assert not commercial.q.jobs


def test_a_missing_reserved_ledger_is_unreadable(commercial):
    eid = prepared()
    arm(eid)
    (commercial.root / "experiment_execution" / (eid + ".json")).unlink()
    refused("experiment_checkpoint_unreadable", engine.advance_experiment, eid)


def test_a_replay_after_a_restart_cannot_resubmit(commercial):
    eid = prepared()
    session, state = arm(eid)
    submit(session, state["next_call"])
    fresh, again = arm(eid, ChatSession())
    assert again["status"] == "submitted"
    refused("experiment_effect_already_reserved", submit, fresh, state["next_call"])
    assert len(commercial.q.jobs) == 1


# ── P5: the job and the run are this ledger's ──────────────────────────────


def test_a_job_of_another_experiment_is_refused(commercial, monkeypatch):
    first = prepared(step("capex", "high"), request_id="a")
    session, state = arm(first)
    submit(session, state["next_call"])
    finish(commercial, commercial.q.jobs[-1], monkeypatch)
    second = prepared(step("opex", "low"), request_id="b")
    session, state = arm(second)
    submit(session, state["next_call"])
    finish(commercial, commercial.q.jobs[-1], monkeypatch)
    path = commercial.root / "experiment_execution" / (second + ".json")
    data = json.loads(path.read_text())
    data["job_id"] = str(commercial.q.jobs[0].id)  # the first experiment's job
    path.write_text(json.dumps(data))
    view = engine.refresh_experiment(second)
    assert (
        view["status"] == "unavailable"
        and view["last_error"] == "experiment_source_unavailable"
    )


def test_a_restarted_queue_still_refuses_a_job_another_ledger_claims(
    commercial, monkeypatch
):
    first = prepared(step("capex", "high"), request_id="a")
    session, state = arm(first)
    submit(session, state["next_call"])
    finish(commercial, commercial.q.jobs[-1], monkeypatch)
    second = prepared(step("opex", "low"), request_id="b")
    session, state = arm(second)
    submit(session, state["next_call"])
    finish(commercial, commercial.q.jobs[-1], monkeypatch)
    commercial.q._jobs.clear()  # only the public rows survive a restart
    path = commercial.root / "experiment_execution" / (second + ".json")
    data = json.loads(path.read_text())
    data["job_id"] = str(commercial.q.jobs[0].id)
    path.write_text(json.dumps(data))
    assert (
        engine.refresh_experiment(second)["last_error"]
        == "experiment_source_unavailable"
    )
    # Fail closed: with two ledgers claiming one job, neither reads completed.
    assert (
        engine.refresh_experiment(first)["last_error"]
        == "experiment_source_unavailable"
    )


def test_a_job_of_another_project_is_refused(commercial, monkeypatch):
    eid = prepared()
    session, state = arm(eid)
    submit(session, state["next_call"])
    finish(commercial, commercial.q.jobs[0], monkeypatch)
    commercial.keys[commercial.q.jobs[0].id] = "other:project"
    view = engine.refresh_experiment(eid)
    assert (
        view["status"] == "unavailable"
        and view["last_error"] == "experiment_source_unavailable"
    )


def test_a_job_carrying_another_run_is_refused(commercial, monkeypatch):
    eid = prepared()
    session, state = arm(eid)
    submit(session, state["next_call"])
    finish(commercial, commercial.q.jobs[0], monkeypatch)
    job = commercial.q.jobs[0]
    spec = json.loads(job.solver_config_json)
    spec["chat_step"]["run_id"] = "ics-" + "0" * 24
    job.solver_config_json = json.dumps(spec)
    assert (
        engine.refresh_experiment(eid)["last_error"] == "experiment_source_unavailable"
    )


@pytest.mark.parametrize(
    "run_id", ["ics-XYZ", "q-" + "0" * 32, None, "ics-" + "0" * 25]
)
def test_a_returned_run_id_off_the_pattern_is_never_recorded(commercial, run_id):
    eid = prepared()
    session, state = arm(eid)

    def queued(**args):
        got = chat_tools.DISPATCHERS[TOOL](**args)
        return {**got, "run_id": run_id}

    with ics.card_scope(ics.card(state["next_call"]["args"])):
        engine.invoke(session, TOOL, state["next_call"]["args"], queued)
    data = ledger(commercial, eid)
    assert (
        data["status"] == "uncertain"
        and data["job_id"] is None
        and data["run_id"] is None
    )


# ── P7: currency ───────────────────────────────────────────────────────────


def test_steps_in_different_currencies_do_not_compare(commercial, monkeypatch):
    first, _ = completed_case(commercial, monkeypatch, request_id="a")
    commercial.state["base"]["currency"] = "USD"
    second, _ = completed_case(commercial, monkeypatch, "opex", "low", request_id="b")
    report = comparison.compare_experiments(second, first)
    assert report["comparable"] is False and report["incomparable_reasons"] == [
        "comparison_currency_differs"
    ]
    assert report["deltas"] == {}


# ── P10: execution admission ───────────────────────────────────────────────


def test_runnable_admits_one_commercial_case_only():
    assert engine.runnable("commercial", 1) is True
    assert engine.runnable("commercial", 2) is False
    assert (
        engine.runnable("reliability", 1) is False
        and engine.runnable("gridspine", 1) is False
    )


def test_a_brief_agrees_for_one_commercial_case_and_refuses_two():
    from services.assistant_tasks import _check_runnable

    one = [
        {
            "tool": "start_experiment",
            "args": {
                "domain": "commercial",
                "cases": [{"id": "a", "changes": [step()]}],
            },
        }
    ]
    _check_runnable({"cases": []}, one)
    two = [
        {
            "tool": "start_experiment",
            "args": {
                "domain": "commercial",
                "cases": [
                    {"id": "a", "changes": [step()]},
                    {"id": "b", "changes": [step("opex")]},
                ],
            },
        }
    ]
    refused("experiment_domain_unsupported", _check_runnable, {"cases": []}, two)


def test_an_edit_after_arming_refuses_a_further_advance_before_submission(commercial):
    eid = prepared()
    arm(eid)
    commercial.state["base"]["assumptions_hash"] = "h-edited"
    refused("experiment_preflight_required", engine.advance_experiment, eid)
    assert not commercial.q.jobs and ledger(commercial, eid)["status"] == "ready"


@pytest.mark.parametrize("error", [OSError, RuntimeError, KeyError, ValueError])
def test_an_unreadable_saved_project_reads_could_not_check(
    commercial, monkeypatch, error, caplog
):
    eid = prepared()

    def broken(_key):
        raise error("half-written network.nc")

    monkeypatch.setattr(ics, "_binding", broken)
    caplog.set_level("INFO", logger="services.experiments")
    assert ex.get_experiment(eid)["preflight"] == {
        "status": "unchecked",
        "reason": "experiment_source_unavailable",
    }
    refused("experiment_preflight_required", arm, eid)
    (logged,) = [r for r in caplog.records if r.name == "services.experiments"][:1]
    assert logged.levelname == "ERROR" and logged.exc_info[0] is error
    assert "half-written network.nc" in caplog.text and "Traceback" in caplog.text


@pytest.mark.parametrize(
    "binding, detail",
    [
        ({}, None),  # a malformed binding
        (None, {"error_kind": "job_not_found"}),  # a refusal that is not a guard's
        (None, "plain"),
    ],
)
def test_an_unexpected_binding_failure_is_logged_with_its_traceback(
    commercial, monkeypatch, caplog, binding, detail
):
    eid = prepared()

    def odd(_key):
        if detail is not None:
            raise HTTPException(404, detail)
        return binding, None, None

    monkeypatch.setattr(ics, "_binding", odd)
    caplog.set_level("INFO", logger="services.experiments")
    assert ex.get_experiment(eid)["preflight"]["status"] == "unchecked"
    errors = [r for r in caplog.records if r.levelname == "ERROR"]
    assert errors and errors[0].exc_info and "Traceback" in caplog.text


def test_a_busy_binding_is_logged_without_an_error(commercial, caplog):
    eid = prepared()
    commercial.state["refuse"] = "ic_sensitivity_network_busy"
    caplog.set_level("INFO", logger="services.experiments")
    ex.get_experiment(eid)
    levels = {r.levelname for r in caplog.records if r.name == "services.experiments"}
    assert levels == {"INFO"}


# ── P12: probes for the mutation survivors ─────────────────────────────────


def test_finite_rejects_bool_text_and_nonfinite():
    from harness import experiment_commercial as C

    assert C._finite(1) and C._finite(0.5)
    assert not any(C._finite(v) for v in (True, "1", None, float("nan"), float("inf")))


def _attempt(i, tool=TOOL, status="returned"):
    return {"id": f"{i:032x}", "tool": tool, "status": status, "started_at": 1.0}


LEDGER_CORRUPTIONS = {
    "version bool": lambda d: d.update(version=True),
    "version 2": lambda d: d.update(version=2),
    "cancelled int": lambda d: d.update(cancelled=0),
    "status bogus": lambda d: d.update(status="bogus"),
    "job_status": lambda d: d.update(job_status="x"),
    "started_at inf": lambda d: d.update(started_at=float("inf")),
    "started_at nan": lambda d: d.update(started_at=float("nan")),
    "started_at text": lambda d: d.update(started_at="1.0"),
    "started_at bool": lambda d: d.update(started_at=True),
    "started_at none": lambda d: d.update(started_at=None),
    "attempts text": lambda d: d.update(attempts="x"),
    "npv text": lambda d: d.update(npv="1"),
    "irr nan": lambda d: d.update(irr=float("nan")),
    "currency long": lambda d: d.update(currency="X" * 17),
    "currency int": lambda d: d.update(currency=1),
    "last_error int": lambda d: d.update(last_error=1),
    "last_error long": lambda d: d.update(last_error="e" * 101),
    "evidence digest": lambda d: d.update(evidence_sha256="z" * 64),
    "evidence int": lambda d: d.update(evidence_sha256=1),
    "run_id int": lambda d: d.update(run_id=1),
    "run_id off pattern": lambda d: d.update(run_id="ics-!"),
    "job_id": lambda d: d.update(job_id="nope"),
    "project_id": lambda d: d.update(project_id="other"),
    "experiment_id": lambda d: d.update(experiment_id="other"),
    "plan digest": lambda d: d.update(plan_sha256="0" * 64),
    "preflight digest": lambda d: d.update(preflight_sha256="0" * 64),
    "extra key": lambda d: d.update(extra=1),
    "attempt keys": lambda d: d.update(attempts=[{"id": "0" * 32}]),
    "attempt id": lambda d: d.update(
        status="submitted", attempts=[{**_attempt(0), "id": "z" * 32}]
    ),
    "attempt tool": lambda d: d.update(
        status="submitted", attempts=[_attempt(0, tool="x")]
    ),
    "attempt status": lambda d: d.update(
        status="submitted", attempts=[_attempt(0, status="x")]
    ),
    "attempt started_at": lambda d: d.update(
        status="submitted", attempts=[{**_attempt(0), "started_at": "1"}]
    ),
    "attempt duplicate": lambda d: d.update(
        status="submitted", attempts=[_attempt(0), _attempt(0, tool="wait_for_job")]
    ),
    "two submissions": lambda d: d.update(
        status="submitted", attempts=[_attempt(0), _attempt(1)]
    ),
    "too many attempts": lambda d: d.update(
        status="submitted",
        attempts=[_attempt(0)]
        + [_attempt(i, tool="wait_for_job") for i in range(1, 200)],
    ),
    "submitted without a submission": lambda d: d.update(status="submitted"),
    "job without a submission": lambda d: d.update(job_id=str(uuid.uuid4())),
    "run without a job": lambda d: d.update(
        status="submitted", attempts=[_attempt(0)], run_id="ics-" + "0" * 24
    ),
    "completed while queued": lambda d: d.update(
        status="completed",
        attempts=[_attempt(0)],
        job_id=str(uuid.uuid4()),
        run_id="ics-" + "0" * 24,
        job_status="queued",
        evidence_sha256="0" * 64,
        npv=1.0,
    ),
    "completed without npv": lambda d: d.update(
        status="completed",
        attempts=[_attempt(0)],
        job_id=str(uuid.uuid4()),
        run_id="ics-" + "0" * 24,
        job_status="completed",
        evidence_sha256="0" * 64,
    ),
    "ready with attempts": lambda d: d.update(
        attempts=[_attempt(0, tool="wait_for_job")]
    ),
}


@pytest.mark.parametrize("name", LEDGER_CORRUPTIONS)
def test_every_ledger_field_is_checked_before_it_is_trusted(commercial, name):
    eid = prepared()
    arm(eid)
    path = commercial.root / "experiment_execution" / (eid + ".json")
    data = json.loads(path.read_text())
    LEDGER_CORRUPTIONS[name](data)
    path.write_text(json.dumps(data))
    refused("experiment_checkpoint_unreadable", engine.refresh_experiment, eid)
    assert not commercial.q.jobs


def test_a_symlinked_ledger_is_unreadable(commercial):
    eid = prepared()
    directory = commercial.root / "experiment_execution"
    directory.mkdir(exist_ok=True)
    (directory / (eid + ".json")).symlink_to(directory / "missing.json")
    refused("experiment_checkpoint_unreadable", engine.advance_experiment, eid)
    assert not commercial.q.jobs


def test_a_restarted_queue_still_completes_its_own_step(commercial, monkeypatch):
    eid = prepared()
    session, state = arm(eid)
    submit(session, state["next_call"])
    finish(commercial, commercial.q.jobs[-1], monkeypatch)
    commercial.q._jobs.clear()  # only the public row survives a restart
    assert engine.refresh_experiment(eid)["status"] == "completed"


def test_a_job_with_no_chat_step_is_refused(commercial, monkeypatch):
    eid = prepared()
    session, state = arm(eid)
    submit(session, state["next_call"])
    finish(commercial, commercial.q.jobs[0], monkeypatch)
    job = commercial.q.jobs[0]
    spec = json.loads(job.solver_config_json)
    spec.pop("chat_step")
    job.solver_config_json = json.dumps(spec)
    assert (
        engine.refresh_experiment(eid)["last_error"] == "experiment_source_unavailable"
    )


def test_another_file_claiming_the_run_is_refused(commercial, monkeypatch):
    eid = prepared()
    session, state = arm(eid)
    got = submit(session, state["next_call"])
    finish(commercial, commercial.q.jobs[0], monkeypatch)
    directory = commercial.root / "experiment_execution"
    (directory / "other.json").write_text(json.dumps({"run_id": got["run_id"]}))
    (directory / "unreadable.json").write_text("{")
    (directory / "listed.json").write_text("[]")
    view = engine.refresh_experiment(eid)
    assert view["last_error"] == "experiment_source_unavailable"


def test_unrelated_or_symlinked_ledgers_do_not_claim_the_run(commercial, monkeypatch):
    eid = prepared()
    session, state = arm(eid)
    submit(session, state["next_call"])
    finish(commercial, commercial.q.jobs[0], monkeypatch)
    directory = commercial.root / "experiment_execution"
    (directory / "unreadable.json").write_text("{")
    (directory / "listed.json").write_text("[]")
    (directory / "linked.json").symlink_to(directory / (eid + ".json"))
    assert engine.refresh_experiment(eid)["status"] == "completed"


@pytest.mark.parametrize("name", ["job_id", "run_id"])
def test_a_manifest_of_another_run_or_job_never_completes(
    commercial, monkeypatch, name
):
    eid = prepared()
    session, state = arm(eid)
    got = submit(session, state["next_call"])
    finish(commercial, commercial.q.jobs[0], monkeypatch)
    _tamper_manifest(commercial, got["run_id"], lambda m: m.update({name: "x"}))
    view = engine.refresh_experiment(eid)
    assert view["status"] == "unavailable" and view["last_error"] in (
        "experiment_evidence_unavailable",
        "experiment_evidence_mismatch",
    )


@pytest.mark.parametrize("currency, shown", [("X" * 16, "X" * 16), ("X" * 17, None)])
def test_an_overlong_currency_is_never_shown(commercial, monkeypatch, currency, shown):
    commercial.state["base"]["currency"] = currency
    _eid, view = completed_case(commercial, monkeypatch)
    assert view["status"] == "completed" and view["currency"] == shown


def test_a_completed_view_names_its_evidence_tools_and_reserved_effect(
    commercial, monkeypatch
):
    eid, view = completed_case(commercial, monkeypatch)
    run_id = view["run_id"]
    assert view["evidence_tools"] == {
        "get_run_evidence": {"run_id": run_id},
        "export_run_evidence": {"run_id": run_id},
    }
    assert view["case_effects_reserved"] is True and view["executed"] is True


def test_an_uncertain_case_reads_executed_unknown(commercial):
    eid = prepared()
    session, state = arm(eid)

    def boom(**_args):
        raise RuntimeError("queue down")

    with ics.card_scope(ics.card(state["next_call"]["args"])):
        with pytest.raises(RuntimeError):
            engine.invoke(session, TOOL, state["next_call"]["args"], boom)
    view = engine.refresh_experiment(eid)
    assert view["status"] == "uncertain" and view["executed"] is None
    assert view["case_effects_reserved"] is True


def test_a_spent_attempt_budget_offers_no_further_call(commercial):
    eid = prepared()
    session, state = arm(eid)
    submit(session, state["next_call"])
    record = json.loads((commercial.root / "experiments" / (eid + ".json")).read_text())
    path = commercial.root / "experiment_execution" / (eid + ".json")
    data = json.loads(path.read_text())
    cap = record["limits"]["max_tool_attempts"]
    data["attempts"] += [
        _attempt(i, tool="wait_for_job") for i in range(1, cap)
    ]  # exactly at the cap
    path.write_text(json.dumps(data))
    view = engine.advance_experiment(eid)
    assert view["status"] == "submitted" and "next_call" not in view
    refused(
        "experiment_budget_exhausted",
        engine.invoke,
        session,
        "wait_for_job",
        {"job_id": data["job_id"], "timeout_seconds": 1},
        chat_tools.DISPATCHERS["wait_for_job"],
    )


def test_an_advance_after_arming_rechecks_the_stored_plan(commercial):
    eid = prepared()
    arm(eid)
    path = commercial.root / "experiments" / (eid + ".json")
    record = json.loads(path.read_text())
    record["preflight"]["status"] = "stale"
    path.write_text(json.dumps(record))
    with pytest.raises(HTTPException):
        engine.advance_experiment(eid)
    assert not commercial.q.jobs


@pytest.mark.parametrize("timeout", [26, 999, -1, "5", float("nan"), True])
def test_a_wait_outside_its_bound_is_refused(commercial, timeout):
    eid = prepared()
    session, state = arm(eid)
    got = submit(session, state["next_call"])
    refused(
        "experiment_wait_unavailable",
        engine.invoke,
        session,
        "wait_for_job",
        {"job_id": got["job_id"], "timeout_seconds": timeout},
        chat_tools.DISPATCHERS["wait_for_job"],
    )


@pytest.mark.parametrize("timeout", [0, 25])
def test_a_bounded_wait_for_the_tracked_job_is_recorded(commercial, timeout):
    eid = prepared()
    session, state = arm(eid)
    got = submit(session, state["next_call"])
    calls = []

    def wait(**args):
        calls.append(args)
        return {"status": "queued", "job_id": args["job_id"]}

    engine.invoke(
        session,
        "wait_for_job",
        {"job_id": got["job_id"], "timeout_seconds": timeout},
        wait,
    )
    assert calls == [{"job_id": got["job_id"], "timeout_seconds": timeout}]
    tools = [a["tool"] for a in ledger(commercial, eid)["attempts"]]
    assert tools == [TOOL, "wait_for_job"]


def test_a_wait_for_another_job_stays_ordinary(commercial):
    eid = prepared()
    session, state = arm(eid)
    submit(session, state["next_call"])
    other = str(uuid.uuid4())
    seen = []
    engine.invoke(
        session,
        "wait_for_job",
        {"job_id": other, "timeout_seconds": 999},
        lambda **a: seen.append(a) or {"status": "unknown"},
    )
    assert seen == [{"job_id": other, "timeout_seconds": 999}]
    assert [a["tool"] for a in ledger(commercial, eid)["attempts"]] == [TOOL]


def test_a_cancelled_case_refuses_its_tracked_wait(commercial):
    eid = prepared()
    session, state = arm(eid)
    got = submit(session, state["next_call"])
    engine.cancel_experiment(eid)
    refused(
        "experiment_effect_already_reserved",
        engine.invoke,
        session,
        "wait_for_job",
        {"job_id": got["job_id"], "timeout_seconds": 1},
        chat_tools.DISPATCHERS["wait_for_job"],
    )


@pytest.mark.parametrize(
    "result",
    [
        {"status": "failed"},
        {"status": "queued", "job_id": "nope"},
        "queued",
    ],
)
def test_a_receipt_that_is_not_queued_is_never_recorded(commercial, result):
    eid = prepared()
    session, state = arm(eid)

    def receipt(**args):
        got = chat_tools.DISPATCHERS[TOOL](**args)
        if isinstance(result, dict):
            return {**got, **result}
        return result

    with ics.card_scope(ics.card(state["next_call"]["args"])):
        engine.invoke(session, TOOL, state["next_call"]["args"], receipt)
    data = ledger(commercial, eid)
    assert data["status"] == "uncertain" and data["job_id"] is None


def test_commercial_deltas_report_percent_and_skip_what_is_missing():
    from harness import experiment_commercial as C

    got = C.deltas(
        {"npv": 110.0, "irr": 0.1, "currency": "EUR"}, {"npv": 90.0, "irr": 0.08}
    )
    assert got["npv"]["delta"] == {"value": 20.0, "unit": "EUR"}
    assert got["npv"]["delta_pct"] == pytest.approx(20 / 90 * 100)
    assert "irr" in got
    assert "irr" not in C.deltas(
        {"npv": 1.0, "currency": "EUR"}, {"npv": 1.0, "irr": 0.1}
    )
    assert C.deltas({"npv": 1e308, "currency": "EUR"}, {"npv": -1e308}) is None
    negative = C.deltas({"npv": -50.0, "currency": "EUR"}, {"npv": -100.0})["npv"]
    assert negative["delta"]["value"] == 50.0 and negative["delta_pct"] == 50.0
    tiny = C.deltas({"npv": 1.0, "currency": "EUR"}, {"npv": 1e-320})["npv"]
    assert tiny["delta"]["value"] == pytest.approx(1.0) and tiny["delta_pct"] is None
    assert (
        C.deltas({"npv": 1.0, "currency": "EUR"}, {"npv": 0.0})["npv"]["delta_pct"]
        is None
    )


# ── P12: experiments.py guards ─────────────────────────────────────────────


@pytest.mark.parametrize(
    "cases",
    [
        "x",
        [1],
        [{"changes": "x"}],
        [{"changes": [step(), step()]}],
        [{"changes": [1]}],
        [{"changes": [{**step(), "unit": "EUR"}]}],
        [{"changes": [step(driver="capex.x")]}],
        [{"changes": [{**step(), "path": "network.sensitivity.capex"}]}],
    ],
)
def test_only_the_one_sensitivity_shape_is_a_commercial_step(cases):
    assert ex.commercial_step(cases) is None


def test_the_step_shape_under_another_domain_is_refused():
    with pytest.raises(HTTPException):
        ex.start_experiment(
            title="t",
            request_id="n",
            domain="network",
            cases=[{"id": "c", "changes": [step()]}],
        )


@pytest.mark.parametrize(
    "change",
    [
        lambda r: r["preflight"].update(exact_input_fingerprint="b" * 64),
        lambda r: r["preflight"]["baseline"].update(assumptions_hash="h" * 129),
        lambda r: r["preflight"]["baseline"].update(assumptions_hash=""),
        lambda r: r["preflight"]["baseline"].update(kind="run"),
        lambda r: r["operations"].append({"kind": "x"}),
        lambda r: r.update(baseline_run_id="ics-" + "0" * 24),
    ],
)
def test_a_tampered_commercial_preflight_is_unreadable(commercial, change):
    eid = prepared()
    path = commercial.root / "experiments" / (eid + ".json")
    record = json.loads(path.read_text())
    change(record)
    path.write_text(json.dumps(record))
    refused("experiment_checkpoint_unreadable", ex.get_experiment, eid)


@pytest.mark.parametrize(
    "field, value",
    [
        ("fingerprint", "xyz"),
        ("fingerprint", None),
        ("assumptions_hash", "h" * 129),
        ("assumptions_hash", ""),
        ("assumptions_hash", None),
    ],
)
def test_an_unusable_binding_refuses_prepare(commercial, field, value):
    eid = plan()["experiment_id"]
    commercial.state["base"][field] = value
    before = snapshot(commercial.root)
    refused("experiment_context_changed", ex.prepare_experiment, eid)
    assert snapshot(commercial.root) == before


@pytest.mark.parametrize(
    "tool", ["start_experiment", "prepare_experiment", "advance_experiment"]
)
def test_the_catalogue_names_exactly_the_server_drivers(tool):
    import re

    from harness import catalogue
    from services.finance import sensitivity as S

    (entry,) = [t for t in catalogue.TOOLS if t["name"] == tool]
    (listed,) = re.findall(r"drivers ([a-z_, ]+)\)", entry["description"])
    assert [d.strip() for d in listed.split(",")] == list(S.DRIVER_BY_KEY)
