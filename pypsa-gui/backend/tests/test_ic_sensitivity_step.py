"""Live-voice 24 PR-A: one investment-case sensitivity step from chat
(`run_investment_sensitivity_step`, GK B (109) C1-C6). Without a solve: the
typed refusals before any card (C5), the card's binding re-read at approve and
at queue time (C1), one job per card (C2), no overlap with the panel's chain
(C3), and the step's run evidence, an attempt row then one outcome row, with
values only when the step finished (C6). The real solve on a fixture is in
`test_ic_sensitivity_step_e2e.py`."""

from __future__ import annotations

import json
import threading
import types
import uuid
from pathlib import Path

import pytest
from fastapi import HTTPException

from services import ic_sensitivity as ics
from services import run_evidence as RE
from services.finance import sensitivity as S
from services.finance.case import FinanceRefused

BASE = {
    "assumptions_hash": "h0",
    "report_hash": "r0",
    "fingerprint": "f0",
    "campus_digest": None,
    "owner": "IPP",
    "growth_flags": [],
    "npv": 100.0,
    "irr": 0.08,
    "currency": "EUR",
}


def refused(kind, call, *args, **kw):
    with pytest.raises(HTTPException) as failure:
        call(*args, **kw)
    assert failure.value.detail["error_kind"] == kind, failure.value.detail
    return failure.value.detail


class _Queue:
    """The run queue's one-job-per-project rule, as `enqueue_unique` keeps it."""

    def __init__(self):
        self.jobs = []

    def enqueue_unique(
        self,
        project_id,
        *,
        project_key,
        storage_dir,
        solver_config_json,
        enqueued_by_user_id=None,
        kind=None,
    ):
        for job in self.jobs:
            if job.project_id == project_id and job.status in ("queued", "running"):
                return job, False
        job = types.SimpleNamespace(
            id=uuid.uuid4(),
            project_id=project_id,
            project_key=project_key,
            storage_dir=storage_dir,
            solver_config_json=solver_config_json,
            enqueued_by_user_id=enqueued_by_user_id,
            kind=kind,
            status="queued",
        )
        self.jobs.append(job)
        return job, True

    def get_job(self, job_id):
        return next(({"status": j.status} for j in self.jobs if j.id == job_id), None)

    def abort(self, job_id):
        pass


@pytest.fixture
def env(tmp_path, monkeypatch):
    """The panel's guards pass on base `state["base"]`; the queue is `_Queue`."""
    from routers import results as R
    from services import solve_queue as sq

    ctx = types.SimpleNamespace(
        storage_dir=tmp_path, loaded_project="P", project_uuid="p-1", registry_key="o:u"
    )
    state = {"base": dict(BASE), "calls": 0}

    def base():
        state["calls"] += 1
        return ctx, dict(state["base"])

    q = _Queue()
    monkeypatch.setattr(R, "_ics_base", base)
    monkeypatch.setattr(sq, "solve_queue", q)
    monkeypatch.setattr(RE, "_authority", lambda: (tmp_path, "p-1", "u-1"))
    return types.SimpleNamespace(root=tmp_path, q=q, state=state, ctx=ctx)


def _queue(args, bound):
    with ics.card_scope(bound):
        return ics.queue_step(args, user_id="u-1")


def _runs(root: Path) -> dict[str, dict]:
    out = {}
    for d in sorted((root / "run_evidence").glob("*")):
        m = d / "manifest.json"
        r = d / "running.json"
        out[d.name] = json.loads((m if m.exists() else r).read_text())
    return out


ARGS = {"driver": "capex", "side": "high"}


# ── C5: the arguments ──────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "args, kind",
    [
        ({"driver": "wind_speed", "side": "low"}, "sensitivity_step_unknown_driver"),
        ({"driver": "capex", "side": "middle"}, "sensitivity_step_unknown_side"),
        (
            {"driver": "capex", "side": "low", "step": 0.3},
            "sensitivity_step_numeric_step",
        ),
        ({"driver": "capex", "side": 0.3}, "sensitivity_step_numeric_step"),
        (
            {"driver": "capex", "side": "low", "path": "commercial.ppa"},
            "sensitivity_step_path_refused",
        ),
        (
            {"driver": "capex", "side": "low", "storage_dir": "/tmp"},
            "sensitivity_step_path_refused",
        ),
    ],
)
def test_a_bad_argument_refuses_before_any_card(env, args, kind):
    refused(kind, ics.card, args)
    assert env.state["calls"] == 0 and not env.q.jobs


def test_the_step_is_the_servers_for_the_driver(env):
    got = ics.card({"driver": "ppa_price", "side": "low"})
    assert got["key"] == "ppa_price:low" and got["step"] == -0.10
    assert got["fingerprint"] == "f0" and got["assumptions_hash"] == "h0"


# ── C5: the panel's guards, each its own kind ──────────────────────────────


@pytest.fixture
def guards(tmp_path, monkeypatch):
    """The REAL `_ics_base`, every guard passing until a test breaks one."""
    from routers import results as R
    from services import dirty_state
    from services.finance import investment_case_runner as icr
    from services.pypsa_service import PyPSAService

    ctx = types.SimpleNamespace(
        storage_dir=tmp_path, loaded_project="P", project_uuid="p-1", registry_key="o:u"
    )
    stored = {"npv_at_wacc": 1.0, "project_irr_post_tax": 0.1, "assumptions_hash": "r0"}
    monkeypatch.setattr(R, "_solver_in_flight", lambda: False)
    monkeypatch.setattr(R, "_state", {"investment_case": None, "solver_config": None})
    monkeypatch.setattr(R, "_ics_stored_report", lambda: dict(stored))
    monkeypatch.setattr(R, "_ic_current_assumptions", lambda: (("h0", {}), None))
    monkeypatch.setattr(icr, "staleness", lambda *a, **kw: {"stale": False})
    monkeypatch.setattr(PyPSAService, "get_active_context", staticmethod(lambda: ctx))
    monkeypatch.setattr(dirty_state, "is_dirty", lambda c: False)
    monkeypatch.setattr(
        R, "_ic_read_campus", lambda f: types.SimpleNamespace(extras=(), digest=None)
    )
    monkeypatch.setattr(PyPSAService, "get_lock", staticmethod(threading.Lock))
    monkeypatch.setattr(PyPSAService, "get_network", staticmethod(lambda: None))
    import services.workflow_tools as wt

    monkeypatch.setattr(wt, "_network_input_fingerprint", lambda c, **kw: "f0")
    monkeypatch.setattr(wt, "_network_copy", lambda n: n)
    monkeypatch.setattr(ics, "saved_base", lambda *a, **kw: ("h0", "f0"))
    monkeypatch.setattr(R, "_ic_growth_flags", lambda: ())
    return types.SimpleNamespace(
        R=R, ctx=ctx, mp=monkeypatch, dirty=dirty_state, icr=icr
    )


def test_every_guard_passing_gives_a_card(guards):
    assert ics.card(ARGS)["key"] == "capex:high"


def test_the_base_keeps_the_note_of_its_irr_after_tax(guards):
    assert "irr_note" not in guards.R._ics_base()[1]
    payload = {"irr_notes": {"project_post_tax": "why", "project_pre_tax": "other"}}
    stored = {
        **guards.R._ics_stored_report(),
        "sections": {"project": {"payload": payload}},
    }
    guards.mp.setattr(guards.R, "_ics_stored_report", lambda: stored)
    assert guards.R._ics_base()[1]["irr_note"] == "why"


def test_a_run_from_before_shows_the_note_of_its_own_case(guards):
    stored = guards.R._ics_stored_report()
    payload = {"irr_notes": {"project_post_tax": "why"}}
    stored["sections"] = {"project": {"payload": payload}}
    guards.mp.setattr(guards.R, "_ics_stored_report", lambda: stored)
    kept = {"base": {"npv": 1.0, "irr": 0.1, "report_hash": "r0"}, "steps": {}}
    guards.mp.setattr(ics, "settle", lambda _dir: kept)
    read = guards.R.get_investment_case_sensitivities()
    assert read["out_of_date"] is False and read["base"]["irr_note"] == "why"
    # A later case's note is not this run's.
    kept["base"]["report_hash"] = "older"
    read = guards.R.get_investment_case_sensitivities()
    assert read["out_of_date"] is True and "irr_note" not in read["base"]


def test_the_steps_read_the_saved_copys_hash_and_the_screen_the_reports(guards):
    """The two differ on an unchanged project: neither may stand in for the other."""
    base = guards.R._ics_base()[1]
    assert (base["assumptions_hash"], base["report_hash"]) == ("h0", "r0")
    kept = {"base": base, "steps": {}}
    guards.mp.setattr(ics, "settle", lambda _dir: kept)
    assert guards.R.get_investment_case_sensitivities()["out_of_date"] is False
    kept["base"] = {**base, "report_hash": "h0"}
    assert guards.R.get_investment_case_sensitivities()["out_of_date"] is True


def test_a_running_solve_refuses_as_busy(guards):
    guards.mp.setattr(guards.R, "_solver_in_flight", lambda: True)
    refused("ic_sensitivity_network_busy", ics.card, ARGS)


def test_a_running_investment_case_refuses_with_its_own_kind(guards):
    guards.mp.setattr(
        guards.R,
        "_state",
        {"investment_case": {"status": "running"}, "solver_config": None},
    )
    refused("ic_sensitivity_case_running", ics.card, ARGS)


def test_a_running_investment_case_refuses_the_chat_step(guards):
    from harness import restrictions
    from services import solve_queue as sq

    # The fixture's project id has no saved-project row; admission is not
    # what this test is about.
    guards.mp.setattr(restrictions, "capture", lambda *a, **k: None)
    q = _Queue()
    guards.mp.setattr(sq, "solve_queue", q)
    guards.mp.setattr(
        guards.R,
        "_state",
        {"investment_case": {"status": "running"}, "solver_config": None},
    )
    frames, result, content = _dispatch(ARGS)
    assert not [e for e, _ in frames if e == "tool_pending_confirmation"]
    assert result.get("is_error") and "ic_sensitivity_case_running" in content
    assert not q.jobs and not (guards.ctx.storage_dir / "run_evidence").exists()


def test_no_investment_case_refuses(guards):
    guards.mp.setattr(guards.R, "_ics_stored_report", lambda: None)
    refused("ic_sensitivity_no_case", ics.card, ARGS)


def test_a_stale_investment_case_refuses(guards):
    guards.mp.setattr(guards.icr, "staleness", lambda *a, **kw: {"stale": True})
    refused("ic_sensitivity_case_stale", ics.card, ARGS)


def test_an_unsaved_project_refuses(guards):
    guards.mp.setattr(guards.dirty, "is_dirty", lambda c: True)
    refused("ic_sensitivity_unsaved", ics.card, ARGS)


def test_a_project_never_saved_refuses(guards):
    guards.ctx.storage_dir = None
    refused("ic_sensitivity_unsaved", ics.card, ARGS)


def test_campus_equipment_in_the_case_refuses(guards):
    guards.mp.setattr(
        guards.R,
        "_ic_read_campus",
        lambda f: types.SimpleNamespace(extras=("gfm",), digest="c"),
    )
    refused("ic_sensitivity_campus_unsupported", ics.card, ARGS)


# ── C1, C2: the card ───────────────────────────────────────────────────────


def test_an_approved_card_queues_one_step_and_its_attempt_row(env):
    bound = ics.card(ARGS)
    ics.require_current(ARGS, bound)
    got = _queue(ARGS, bound)
    assert got["status"] == "queued" and got["step"] == 0.15
    assert [str(j.id) for j in env.q.jobs] == [got["job_id"]]
    spec = json.loads(env.q.jobs[0].solver_config_json)
    assert spec["step"] == "capex:high" and spec["base"]["assumptions_hash"] == "h0"
    run = _runs(env.root)[got["run_id"]]
    assert run["status"] == "running" and run["kind"] == RE.IC_SENSITIVITY_STEP_KIND
    assert run["fingerprint"] == "f0"


def test_no_card_queues_nothing(env):
    refused("sensitivity_step_card_required", ics.queue_step, ARGS)
    refused("sensitivity_step_card_required", ics.require_current, ARGS, None)
    assert not env.q.jobs and not (env.root / "run_evidence").exists()


def test_a_card_queues_at_most_one_step(env):
    bound = ics.card(ARGS)
    _queue(ARGS, bound)
    env.q.jobs[0].status = "completed"  # the project is free again
    refused("sensitivity_step_card_used", _queue, ARGS, bound)
    assert len(env.q.jobs) == 1 and len(_runs(env.root)) == 1


@pytest.mark.parametrize("field", ["fingerprint", "assumptions_hash"])
def test_a_change_between_card_and_approve_revokes_it(env, field):
    bound = ics.card(ARGS)
    env.state["base"][field] = "changed"
    refused("sensitivity_step_card_stale", ics.require_current, ARGS, bound)
    assert not env.q.jobs


def test_another_step_than_the_card_is_refused(env):
    bound = ics.card(ARGS)
    refused(
        "sensitivity_step_card_stale",
        ics.require_current,
        {"driver": "capex", "side": "low"},
        bound,
    )
    refused(
        "sensitivity_step_card_stale", _queue, {"driver": "opex", "side": "high"}, bound
    )
    assert not env.q.jobs


@pytest.mark.parametrize("field", ["fingerprint", "assumptions_hash"])
def test_a_change_between_approve_and_queue_queues_nothing(env, field):
    bound = ics.card(ARGS)
    ics.require_current(ARGS, bound)
    env.state["base"][field] = "changed"
    refused("sensitivity_step_card_stale", _queue, ARGS, bound)
    assert not env.q.jobs and not (env.root / "run_evidence").exists()
    assert bound["used"] is False


def test_a_guard_failing_at_queue_time_queues_nothing(env, monkeypatch):
    from routers import results as R

    bound = ics.card(ARGS)

    def busy():
        raise HTTPException(
            409, {"error_kind": "ic_sensitivity_unsaved", "message": "m"}
        )

    monkeypatch.setattr(R, "_ics_base", busy)
    refused("ic_sensitivity_unsaved", _queue, ARGS, bound)
    assert not env.q.jobs


# ── C3: no overlap with the panel ──────────────────────────────────────────


def test_a_chat_step_refuses_while_the_panels_chain_runs(env, monkeypatch):
    monkeypatch.setattr(
        ics,
        "_enqueue",
        lambda *a, **kw: env.q.enqueue_unique(
            a[0],
            project_key=kw["project_key"],
            storage_dir=kw["storage_dir"],
            solver_config_json="{}",
            kind=ics.KIND,
        ),
    )
    ics.start(project_name="P", project_key="o:u", storage_dir=str(env.root), base=BASE)
    env.q.jobs[0].status = "completed"  # between two of the chain's steps
    monkeypatch.setattr(env.q, "get_job", lambda jid: {"status": "completed"})
    refused("ic_sensitivity_project_busy", ics.card, ARGS)
    assert len(env.q.jobs) == 1


def test_the_panel_refuses_while_a_chat_step_runs(env, monkeypatch):
    monkeypatch.setattr(
        ics,
        "_enqueue",
        lambda *a, **kw: env.q.enqueue_unique(
            a[0],
            project_key=kw["project_key"],
            storage_dir=kw["storage_dir"],
            solver_config_json="{}",
            kind=ics.KIND,
        ),
    )
    _queue(ARGS, ics.card(ARGS))
    refused(
        "ic_sensitivity_project_busy",
        ics.start,
        project_name="P",
        project_key="o:u",
        storage_dir=str(env.root),
        base=BASE,
    )
    assert S.read_record(env.root) is None and len(env.q.jobs) == 1


def test_a_queue_refusal_writes_its_outcome_row_with_no_values(env):
    env.q.enqueue_unique(
        "P", project_key="o:u", storage_dir="", solver_config_json="{}"
    )
    refused("ic_sensitivity_project_busy", _queue, ARGS, ics.card(ARGS))
    (run,) = _runs(env.root).values()
    assert run["status"] == "failed" and run["metrics"] == {} and run["sections"] == {}
    assert run["error"]["error_kind"] == "sensitivity_step_not_queued"


# ── C6: the step and its outcome row ───────────────────────────────────────


@pytest.fixture
def queued(env):
    got = _queue(ARGS, ics.card(ARGS))
    return env, env.q.jobs[0], got["run_id"]


@pytest.mark.parametrize("note, said", [("why", ["IRR: why"]), (None, [])])
def test_a_step_whose_irr_hangs_on_its_early_income_warns(
    queued, monkeypatch, note, said
):
    env, job, run_id = queued
    vals = {"npv": 90.0, "irr": 0.07, "flags": [], "assets": [], "irr_note": note}
    monkeypatch.setattr(ics, "evaluate", lambda *a, **k: vals)
    assert ics.run_queued(job, threading.Event()) == "completed"
    assert RE._load_run(env.root, "p-1", run_id)["warnings"] == said


def test_a_finished_step_publishes_its_values_and_digests(queued, monkeypatch):
    env, job, run_id = queued
    seen = {}

    def fake_eval(sd, name, base, key, stop_event, *, solve=None, digest=False):
        seen.update(key=key, digest=digest, base=base)
        return {
            "npv": 90.0,
            "irr": 0.07,
            "flags": [],
            "assets": ["pv"],
            "assumptions_hash": "h1",
        }

    monkeypatch.setattr(ics, "evaluate", fake_eval)
    assert ics.run_queued(job, threading.Event()) == "completed"
    assert seen == {"key": "capex:high", "digest": True, "base": BASE}
    run = RE._load_run(env.root, "p-1", run_id)
    assert run["status"] == "completed" and run["kind"] == "ic_sensitivity_step"
    assert run["metrics"] == {
        "npv": {"value": 90.0, "unit": "EUR"},
        "irr": {"value": 0.07, "unit": "fraction"},
    }
    step = json.loads(
        (env.root / "run_evidence" / run_id / "sections" / "step.json").read_text()
    )
    assert step == {
        "driver": "capex",
        "side": "high",
        "key": "capex:high",
        "step": 0.15,
        "mode": "relative",
        "unit": "%",
        "basis": "absolute",
        "base_case": False,
        "base_assumptions_hash": "h0",
        "step_assumptions_hash": "h1",
        "input_fingerprint": "f0",
        "flags": [],
    }
    ics.chain(job)  # a chat step is one job: nothing follows it
    assert len(env.q.jobs) == 1 and S.read_record(env.root) is None


@pytest.mark.parametrize(
    "args",
    [{"driver": "ppa_price", "side": "low"}, {"driver": "degradation", "side": "high"}],
)
def test_the_cards_step_is_the_step_the_evidence_records(env, monkeypatch, args):
    """GK B (110): `step` is not in the binding, so the card and the evidence
    each read it from the key; for the same key they must agree."""
    view = ics.card_view(ics.card(args))
    run_id = _queue(args, ics.card(args))["run_id"]
    monkeypatch.setattr(
        ics,
        "evaluate",
        lambda *a, **kw: {
            "npv": 1.0,
            "irr": 0.1,
            "flags": [],
            "assumptions_hash": "h1",
        },
    )
    assert ics.run_queued(env.q.jobs[0], threading.Event()) == "completed"
    step = json.loads(
        (env.root / "run_evidence" / run_id / "sections" / "step.json").read_text()
    )
    shown = {
        k: view[k] for k in ("key", "driver", "side", "step", "mode", "unit", "basis")
    }
    assert shown == {k: step[k] for k in shown}


def _failing(exc):
    def fake_eval(*a, **kw):
        raise exc

    return fake_eval


@pytest.mark.parametrize(
    "exc, status, queue_status, kind",
    [
        (
            ics.StepStale("the saved project changed"),
            "failed",
            "failed",
            "sensitivity_step_stale",
        ),
        (ics.StepAborted(), "interrupted", "aborted", "sensitivity_step_interrupted"),
        (
            S.StepRefused("not_solved", "no answer"),
            "failed",
            "failed",
            "sensitivity_step_failed",
        ),
        (FinanceRefused("no_owner"), "failed", "failed", "sensitivity_step_failed"),
        (RuntimeError("boom"), "failed", "failed", "sensitivity_step_failed"),
    ],
)
def test_a_step_that_does_not_finish_publishes_no_values(
    queued, monkeypatch, exc, status, queue_status, kind
):
    env, job, run_id = queued
    monkeypatch.setattr(ics, "evaluate", _failing(exc))
    assert ics.run_queued(job, threading.Event()) == queue_status
    run = RE._load_run(env.root, "p-1", run_id)
    assert run["status"] == status and run["metrics"] == {} and run["sections"] == {}
    assert run["error"]["error_kind"] == kind
    assert not (env.root / "run_evidence" / run_id / "running.json").exists()


def test_a_stop_after_the_values_publishes_none(queued, monkeypatch):
    env, job, run_id = queued
    stop = threading.Event()

    def fake_eval(*a, **kw):
        stop.set()
        return {"npv": 1.0, "irr": 0.1, "flags": [], "assumptions_hash": "h1"}

    monkeypatch.setattr(ics, "evaluate", fake_eval)
    assert ics.run_queued(job, stop) == "aborted"
    run = RE._load_run(env.root, "p-1", run_id)
    assert run["status"] == "interrupted" and run["metrics"] == {}


def test_a_job_cancelled_before_it_ran_reads_interrupted(queued):
    env, job, run_id = queued
    ics.job_cancelled(job)
    run = RE._load_run(env.root, "p-1", run_id)
    assert run["status"] == "interrupted" and run["metrics"] == {}
    ics.chain_failed(job)  # never stops a panel run it does not own
    assert S.read_record(env.root) is None


def test_the_panels_steps_still_record_no_run_evidence(env, monkeypatch):
    monkeypatch.setattr(
        ics,
        "_enqueue",
        lambda *a, **kw: env.q.enqueue_unique(
            a[0],
            project_key=kw["project_key"],
            storage_dir=kw["storage_dir"],
            solver_config_json=json.dumps({"run_id": kw["run_id"], "step": kw["key"]}),
            kind=ics.KIND,
        ),
    )
    monkeypatch.setattr(
        ics, "evaluate", lambda *a, **kw: {"npv": 1.0, "irr": 0.1, "flags": []}
    )
    ics.start(project_name="P", project_key="o:u", storage_dir=str(env.root), base=BASE)
    assert ics.run_queued(env.q.jobs[0], threading.Event()) == "completed"
    assert not (env.root / "run_evidence").exists()
    assert "assumptions_hash" not in S.read_record(env.root)["steps"]["ppa_price:low"]


# ── through the real loop dispatch (C1, C2: a card in every mode) ──────────


def _dispatch(args, decision="approve", on_card=None):
    from harness import loop
    from services import chat_tools
    from services.chat_service import ChatSession

    session = ChatSession()
    chat_tools.set_chat_session(session)
    frames, collector = [], []
    call = {
        "id": uuid.uuid4().hex,
        "name": "run_investment_sensitivity_step",
        "input": args,
    }
    try:
        for event, data in loop._dispatch_real_tool_call(session, call, collector):
            frames.append((event, data))
            if event == "tool_pending_confirmation":
                if on_card:
                    on_card()
                session.record_decision(data["confirmation_token"], decision)
    finally:
        chat_tools.set_chat_session(None)
    (result,) = [r for r in collector if r.get("type") == "tool_result"]
    content = (
        result["content"]
        if isinstance(result["content"], str)
        else json.dumps(result["content"])
    )
    return frames, result, content


def test_the_loop_cards_then_queues_one_step(env):
    frames, result, content = _dispatch(ARGS)
    (card,) = [d for e, d in frames if e == "tool_pending_confirmation"]
    assert card["safety_tier"] == "execution"
    assert not result.get("is_error"), content
    assert len(env.q.jobs) == 1 and str(env.q.jobs[0].id) in content


def test_the_card_carries_the_servers_step_and_its_words(env):
    frames, _result, _content = _dispatch(
        {"driver": "ppa_price", "side": "low"}, decision="deny"
    )
    (card,) = [d for e, d in frames if e == "tool_pending_confirmation"]
    assert card["step_card"] == {
        "says": "Run one sensitivity step: PPA price \u221210\u00a0%, on a copy of "
        "the saved project, with the other drivers at the base. Its NPV and IRR "
        "are absolute values for this step, and the base case does not change.",
        "key": "ppa_price:low",
        "driver": "ppa_price",
        "side": "low",
        "step": -0.10,
        "mode": "relative",
        "unit": "%",
        "basis": "absolute",
    }


@pytest.mark.parametrize(
    "args, step",
    [
        ({"driver": "capex", "side": "high"}, "Capex +15\u00a0%"),
        ({"driver": "discount_rate", "side": "high"}, "Discount rate +1\u00a0pp"),
        ({"driver": "degradation", "side": "low"}, "Degradation \u22120.25\u00a0pp/yr"),
    ],
)
def test_the_card_names_the_step_as_the_panel_does(env, args, step):
    assert f": {step}, on a copy" in ics.card(args)["says"]


def test_a_declined_card_queues_nothing(env):
    frames, result, _ = _dispatch(ARGS, decision="deny")
    assert [e for e, _ in frames if e == "tool_pending_confirmation"]
    assert result.get("is_error") and not env.q.jobs
    assert not (env.root / "run_evidence").exists()


def test_a_bad_argument_shows_no_card_through_the_loop(env):
    frames, result, content = _dispatch({"driver": "capex", "side": "low", "step": 0.5})
    assert not [e for e, _ in frames if e == "tool_pending_confirmation"]
    assert result.get("is_error") and "sensitivity_step_numeric_step" in content
    assert not env.q.jobs


def test_a_change_between_card_and_approve_refuses_through_the_loop(env):
    def change():
        env.state["base"]["fingerprint"] = "changed"

    frames, result, content = _dispatch(ARGS, on_card=change)
    assert result.get("is_error") and "sensitivity_step_card_stale" in content
    assert not env.q.jobs


# ── edges the mutant run found untested (C9) ───────────────────────────────


@pytest.mark.parametrize(
    "args, kind",
    [
        (
            {"driver": "capex", "side": "low", "step": "0.3"},
            "sensitivity_step_numeric_step",
        ),
        ({"driver": ["capex"], "side": "low"}, "sensitivity_step_unknown_driver"),
        ({"driver": "capex", "side": True}, "sensitivity_step_unknown_side"),
        (None, "sensitivity_step_unknown_driver"),
    ],
)
def test_an_edge_argument_refuses_with_its_own_kind(env, args, kind):
    refused(kind, ics.step_key, args)


def test_a_finished_panel_run_does_not_block_a_chat_step(env):
    S.new_record(env.root, BASE)
    S.stop(env.root, S.read_record(env.root)["run_id"], status="aborted")
    assert ics.card(ARGS)["key"] == "capex:high"


def test_another_project_between_card_and_approve_revokes_it(env):
    bound = ics.card(ARGS)
    env.ctx.project_uuid = "p-2"
    refused("sensitivity_step_card_stale", ics.require_current, ARGS, bound)


def test_a_queue_that_raises_writes_its_outcome_row(env, monkeypatch):
    def boom(*a, **kw):
        raise RuntimeError("db gone")

    monkeypatch.setattr(env.q, "enqueue_unique", boom)
    with pytest.raises(RuntimeError):
        _queue(ARGS, ics.card(ARGS))
    (run,) = _runs(env.root).values()
    assert run["status"] == "failed" and run["metrics"] == {}
    assert run["error"]["error_kind"] == "sensitivity_step_not_queued"


def test_a_step_without_a_finite_npv_publishes_no_values(queued, monkeypatch):
    env, job, run_id = queued
    monkeypatch.setattr(
        ics, "evaluate", lambda *a, **kw: {"npv": None, "irr": 0.1, "flags": []}
    )
    assert ics.run_queued(job, threading.Event()) == "failed"
    run = RE._load_run(env.root, "p-1", run_id)
    assert run["status"] == "failed" and run["metrics"] == {} and run["sections"] == {}


def test_values_that_cannot_be_kept_still_get_an_outcome_row(queued, monkeypatch):
    env, job, run_id = queued
    monkeypatch.setattr(
        ics,
        "evaluate",
        lambda *a, **kw: {
            "npv": 1.0,
            "irr": 0.1,
            "flags": ["f"],
            "assumptions_hash": "h1",
        },
    )
    real = RE.publish_run

    def publish(*a, **kw):
        if kw.get("status") == "completed":
            raise RuntimeError("disk full")
        return real(*a, **kw)

    monkeypatch.setattr(RE, "publish_run", publish)
    assert ics.run_queued(job, threading.Event()) == "failed"
    run = RE._load_run(env.root, "p-1", run_id)
    assert run["status"] == "failed" and run["metrics"] == {}


def test_the_row_keeps_the_flags_and_states_a_missing_currency(env, monkeypatch):
    env.state["base"]["currency"] = None
    got = _queue(ARGS, ics.card(ARGS))
    monkeypatch.setattr(
        ics,
        "evaluate",
        lambda *a, **kw: {
            "npv": 2.0,
            "irr": None,
            "flags": ["capped"],
            "assumptions_hash": "h1",
        },
    )
    assert ics.run_queued(env.q.jobs[0], threading.Event()) == "completed"
    run = RE._load_run(env.root, "p-1", got["run_id"])
    assert run["metrics"] == {"npv": {"value": 2.0, "unit": ""}}
    step = json.loads(
        (
            env.root / "run_evidence" / got["run_id"] / "sections" / "step.json"
        ).read_text()
    )
    assert step["flags"] == ["capped"]
