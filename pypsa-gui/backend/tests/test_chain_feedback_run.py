# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""DC 32 PR2: the chain feedback loop as a durable task (GK B (110) F5-F10, GK B (112) K1-K9). No LP: the plan and
the checks are fakes, the driver (`feedback.run_feedback`) and the store are real."""

from __future__ import annotations

import contextlib
import json
import threading
import uuid
from types import SimpleNamespace

import pypsa
import pytest

from services import study_chain
from services.study_chain import feedback as F
from services.study_chain import feedback_run as FR
from services.study_chain import feedback_store as S
from services.study_chain import feedback_template as FT
from services.study_chain import record as R
from tests.held_lock import held_never_waited

FP = "fp-bound"
ME = "replica-me"


def _plan(cost=100.0, cuts=None, status="converged"):
    return {
        "status": status,
        "verdict": status,
        "cost_eur": cost,
        "sizes": {"gt1": 10.0},
        "cuts": cuts or {},
        "run_id": "inner",
    }


def _ok(**kw):
    return {"ok": True, "evaluated": 1, "source": "fake", **kw}


class FakeTemplate:
    """The Template's surface, with scripted plans and checks."""

    plans: list = [_plan()]
    check_results: list = [_ok()]
    during_plan = None
    seen: dict = {}

    def __init__(
        self,
        network,
        config,
        inp,
        *,
        run_id,
        target_availability,
        stop_event,
        storage_dir,
        sizing,
    ):
        FakeTemplate.seen = {
            "network": network,
            "storage_dir": storage_dir,
            "stop_event": stop_event,
            "target": target_availability,
        }

    @property
    def derate_targets(self):
        return frozenset({"gt1"})

    def plan(self, state):
        if FakeTemplate.during_plan:
            FakeTemplate.during_plan(state)
        return FakeTemplate.plans[min(state["round"], len(FakeTemplate.plans)) - 1]

    def checks(self):
        def ram(p, s):
            return FakeTemplate.check_results[
                min(s["round"], len(FakeTemplate.check_results)) - 1
            ]

        return [("ram", ram)]


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A project folder, a running job of this process, and every heavy seam replaced."""
    job_state = {"status": "running"}
    probe = {"value": None, "calls": 0}
    contexts: list = []
    FakeTemplate.plans, FakeTemplate.check_results, FakeTemplate.during_plan = (
        [_plan()],
        [_ok()],
        None,
    )

    monkeypatch.setattr(FR, "_replica", lambda: ME)
    monkeypatch.setattr(FR, "_job_status", lambda job_id: job_state["status"])
    monkeypatch.setattr(FR, "_fingerprint", lambda ctx: (ctx.fp, frozenset()))
    monkeypatch.setattr(FR, "_row", lambda uid: SimpleNamespace(id=uid, name="p"))
    monkeypatch.setattr(FT, "Template", FakeTemplate)
    from services.adequacy import sizing_loop_runner as slr

    monkeypatch.setattr(slr, "SizingInputs", lambda **kw: kw)
    from services.pypsa_service import PyPSAService

    bind = PyPSAService.solving_context

    @contextlib.contextmanager
    def solving(ctx):
        contexts.append(("in", ctx))
        try:
            with bind(ctx):
                yield
        finally:
            contexts.append(("out", ctx))

    monkeypatch.setattr(PyPSAService, "solving_context", staticmethod(solving))

    def make_job(**spec):
        body = {
            "run_id": "run-1",
            "project_uuid": str(uuid.uuid4()),
            "request": {},
            "grid_code": None,
            "max_rounds": 4,
            "budget_s": None,
            "fingerprint": FP,
            **spec,
        }
        return SimpleNamespace(
            id=uuid.uuid4(),
            storage_dir=str(tmp_path),
            project_id="p",
            project_key="o:p",
            solver_config_json=json.dumps(body),
        )

    def run(job=None, *, stop=None, fp=FP, **kw):
        job = job or make_job()
        network = SimpleNamespace(copy=lambda: network)
        ctx = SimpleNamespace(network=network, fp=fp)
        kw.setdefault("load", lambda sd, name: ctx)
        kw.setdefault(
            "resolve", lambda row, sd, n, req, gc: ({}, {"availability_target": 0.999})
        )
        kw.setdefault(
            "probe",
            lambda *a: (probe.__setitem__("calls", probe["calls"] + 1), probe["value"])[
                1
            ],
        )
        end = FR.run_queued(job, stop or threading.Event(), **kw)
        job_state["error"] = end.error
        return end.status, ctx

    return SimpleNamespace(
        dir=tmp_path,
        job_state=job_state,
        probe=probe,
        contexts=contexts,
        make_job=make_job,
        run=run,
    )


def _attempt(d):
    return next(
        s for s in study_chain.chain_state(d)["stages"] if s["stage"] == "planning"
    )["attempt"]


# ── ends ───────────────────────────────────────────────────────────────────


def test_a_converged_run_writes_planning_and_completes(env):
    status, _ = env.run()
    log = S.read(env.dir)
    assert status == "completed"
    assert log["status"] == "converged"
    assert log["settings"]["owner_replica_id"] == ME
    assert study_chain.chain_state(env.dir)["stages"][0]  # readable
    rec = study_chain.project_meta.read_key(env.dir, study_chain.META_KEY)["records"][
        "planning"
    ]
    assert rec["artefacts"][0]["id"] == "feedback#run-1/r1"


@pytest.mark.parametrize("price", [100.0, 0.0])
def test_the_planning_record_keeps_the_solve_rules_of_its_run(env, monkeypatch, price):
    """E8-42: with a CO2 price the record read out of date as soon as it was written."""
    from services.solver import solve_rules
    from services.solver_service import SolverConfig

    n = pypsa.Network()
    ctx = SimpleNamespace(
        network=n, fp=FP, solver_state={"solver_config": SolverConfig(co2_price=price)}
    )
    env.run(load=lambda sd, name: ctx)

    def because():
        probe = study_chain.NetworkProbe(
            FP,
            None,
            frozenset(),
            solve_rules={
                **solve_rules.touching_in(ctx),
                **solve_rules.cost_touching_in(ctx),
            },
            floor_rules=lambda: solve_rules.touching_with_a_margin(ctx),
        )
        state = study_chain.chain_state(env.dir, probe)
        return next(s for s in state["stages"] if s["stage"] == "planning")[
            "stale_because"
        ]

    assert "solve_rules" not in because()
    rec = study_chain.stored_records(env.dir)["planning"]["inputs"]
    assert rec.get("solve_rules", {}) == ({"co2_in_total": 1} if price else {})
    monkeypatch.setitem(solve_rules.RULES, "later_rule", (1, lambda _n, _cfg: True))
    assert "solve_rules" in because()


def test_the_whole_driver_runs_in_the_private_context(env):
    FakeTemplate.during_plan = lambda s: env.contexts.append(("plan", s["round"]))
    _, ctx = env.run()
    # Before it, the rules of the stored solve are asked about the same project, one at a time.
    asked, driver = env.contexts[:-3], env.contexts[-3:]
    assert driver == [("in", ctx), ("plan", 1), ("out", ctx)]
    assert asked == [("in", ctx), ("out", ctx)] * (len(asked) // 2)
    assert FakeTemplate.seen["network"] is ctx.network


def test_the_snapshot_dir_is_removed_even_on_a_raise(env):
    import os

    def boom(s):
        raise RuntimeError("solver crashed")

    FakeTemplate.during_plan = boom
    status, _ = env.run()
    snap = FakeTemplate.seen["storage_dir"]
    assert snap and not os.path.exists(snap)
    assert status == "failed"
    assert S.read(env.dir)["status"] == "failed"


def test_a_raise_mid_round_fails_the_attempt_and_keeps_the_finished_rounds(env):
    FakeTemplate.plans = [_plan(100.0), _plan(101.0)]
    FakeTemplate.check_results = [_ok(cuts={"pst_rhs_mva": 5.0}), _ok()]

    def boom(s):
        if s["round"] == 2:
            raise RuntimeError("round 2 crashed")

    FakeTemplate.during_plan = boom
    status, _ = env.run()
    log = S.read(env.dir)
    assert status == "failed"
    assert [r["round"] for r in log["rounds"]] == [1]
    assert log["status"] == "failed"
    att = _attempt(env.dir)
    assert att["status"] == R.FAILED and "failed" in att["reason"]


def test_a_stop_reads_stopped_and_aborts_the_job(env):
    FakeTemplate.plans = [_plan(100.0), _plan(101.0)]
    FakeTemplate.check_results = [_ok(cuts={"pst_rhs_mva": 5.0}), _ok()]
    stop = threading.Event()
    FakeTemplate.during_plan = lambda s: stop.set() if s["round"] == 2 else None
    status, _ = env.run(stop=stop)
    log = S.read(env.dir)
    assert status == "aborted"
    assert log["status"] == "stopped" and [r["round"] for r in log["rounds"]] == [1]
    assert _attempt(env.dir)["status"] == R.FAILED


def test_the_budget_end_has_its_own_status(env, monkeypatch):
    FakeTemplate.plans = [_plan(100.0), _plan(101.0)]
    FakeTemplate.check_results = [
        _ok(cuts={"pst_rhs_mva": 5.0}),
        _ok(cuts={"pst_rhs_mva": 4.0}),
    ]
    ticks = iter([0.0, 0.0, 100.0, 100.0, 100.0, 100.0])
    real = F.run_feedback
    monkeypatch.setattr(
        F, "run_feedback", lambda *a, **kw: real(*a, clock=lambda: next(ticks), **kw)
    )
    status, _ = env.run(env.make_job(budget_s=10.0))
    log = S.read(env.dir)
    assert log["status"] == "budget_ended" and len(log["rounds"]) == 1
    assert status == "completed"
    assert "planning" not in (
        study_chain.project_meta.read_key(env.dir, study_chain.META_KEY).get("records")
        or {}
    )


def test_not_converged_without_a_budget_is_not_budget_ended(env):
    FakeTemplate.check_results = [_ok(cuts={"pst_rhs_mva": 5.0 - k}) for k in range(4)]
    env.run(env.make_job(max_rounds=2))
    assert S.read(env.dir)["status"] == "not_converged"


# ── bound inputs (F6, K4) ──────────────────────────────────────────────────


def test_an_edit_between_rounds_stops_at_the_boundary_keeping_round_one(env):
    FakeTemplate.plans = [_plan(100.0), _plan(101.0)]
    FakeTemplate.check_results = [_ok(cuts={"pst_rhs_mva": 5.0}), _ok()]
    env.probe["value"] = "inputs_changed"  # the edit lands after round 1 is saved
    status, _ = env.run()
    log = S.read(env.dir)
    assert log["status"] == "inputs_changed"
    assert [r["round"] for r in log["rounds"]] == [1]
    assert "as it was when the run started" in log["verdict"]
    assert "planning" not in (
        study_chain.project_meta.read_key(env.dir, study_chain.META_KEY).get("records")
        or {}
    )
    assert status == "completed"


def test_a_converged_end_needs_a_fresh_equal_read(env):
    calls = {"n": 0}

    def probe(*a):
        calls["n"] += 1
        return (
            None if calls["n"] == 1 else "inputs_unverified"
        )  # the final read finds the lock held

    env.run(probe=probe)
    log = S.read(env.dir)
    assert calls["n"] == 2
    assert log["status"] == "inputs_unverified"
    assert "planning" not in (
        study_chain.project_meta.read_key(env.dir, study_chain.META_KEY).get("records")
        or {}
    )


def test_a_save_between_start_and_run_ends_before_any_round(env):
    env.run(fp="fp-other")
    log = S.read(env.dir)
    assert log["status"] == "inputs_changed" and log["rounds"] == []


def test_the_probe_never_counts_busy_as_unchanged(monkeypatch, tmp_path):
    from services import ic_sensitivity as ics

    stamp = ics._saved_stamp(str(tmp_path))
    cases = {
        study_chain.NetworkProbe(FP, None, frozenset({FP})): None,
        study_chain.NetworkProbe(
            "fp-new", None, frozenset({"fp-new"})
        ): "inputs_changed",
        study_chain.NetworkProbe(None, study_chain.BUSY): "inputs_unverified",
        study_chain.NetworkProbe(None, study_chain.NO_FINGERPRINT): "inputs_unverified",
        study_chain.NetworkProbe(None, study_chain.NOT_OPEN): None,
    }
    for probe, want in cases.items():
        monkeypatch.setattr(FR, "_probe", lambda name, key, p=probe: p)
        assert FR.inputs_now("p", "o:p", FP, str(tmp_path), stamp) == want, probe
    (tmp_path / "network.nc").write_bytes(b"saved again")
    monkeypatch.setattr(FR, "_probe", lambda name, key: study_chain.NetworkProbe())
    assert FR.inputs_now("p", "o:p", FP, str(tmp_path), stamp) == "inputs_changed"


# ── the lease (K1, K2) ─────────────────────────────────────────────────────


def _running_log(d, *, owner=ME, until=1e12, job_id="job-1", run_id="run-1"):
    S.start(
        d,
        run_id,
        settings={
            "owner_replica_id": owner,
            "lease_until": until,
            "job_id": job_id,
            "max_rounds": 4,
        },
    )


ROW = {
    "round": 1,
    "plan": {"status": "converged", "cost_eur": 1.0, "settled": True},
    "held": {},
}


@pytest.mark.parametrize("part", ["owner", "expired", "job", "job_id", "run"])
def test_each_lease_part_alone_refuses_a_round(tmp_path, monkeypatch, part):
    _running_log(tmp_path)
    monkeypatch.setattr(
        FR, "_job_status", lambda job_id: "aborted" if part == "job" else "running"
    )
    lease = FR.lease_for(
        "job-2" if part == "job_id" else "job-1",
        "other" if part == "owner" else ME,
        clock=lambda: 2e12 if part == "expired" else 0.0,
    )
    run_id = "run-0" if part == "run" else "run-1"
    with pytest.raises(S.FeedbackSuperseded):
        S.save_round(tmp_path, run_id, ROW, lease=lease)
    assert S.read(tmp_path)["rounds"] == []
    with pytest.raises(S.FeedbackSuperseded):
        S.finish(tmp_path, run_id, "not_converged", "x", lease=lease)
    assert S.read(tmp_path)["status"] == "running"


def test_a_held_lease_writes(tmp_path, monkeypatch):
    _running_log(tmp_path)
    monkeypatch.setattr(FR, "_job_status", lambda job_id: "running")
    lease = FR.lease_for("job-1", ME, clock=lambda: 0.0)
    S.save_round(tmp_path, "run-1", ROW, lease=lease)
    S.renew(tmp_path, "run-1", lease, 5.0)
    assert (
        S.read(tmp_path)["lease_until"] == 5.0 and len(S.read(tmp_path)["rounds"]) == 1
    )


def test_a_late_round_after_a_takeover_writes_nothing(env):
    """GK B F1: a second run started after a takeover; the old worker's late round writes nothing."""

    def takeover(s):
        if s["round"] == 2:
            _running_log(env.dir, run_id="run-2", job_id="job-2")

    FakeTemplate.plans = [_plan(100.0), _plan(101.0)]
    FakeTemplate.check_results = [_ok(cuts={"pst_rhs_mva": 5.0}), _ok()]
    FakeTemplate.during_plan = takeover
    env.run()
    log = S.read(env.dir)
    assert (
        log["run_id"] == "run-2" and log["rounds"] == [] and log["status"] == "running"
    )


def test_settle_ends_a_log_whose_job_is_gone_from_this_process(tmp_path, monkeypatch):
    _running_log(tmp_path)
    S.begin_attempt(tmp_path, "run-1")
    monkeypatch.setattr(FR, "_replica", lambda: ME)
    monkeypatch.setattr(FR, "_job_status", lambda job_id: None)
    log, checked = FR.settle(tmp_path)
    assert checked and log["status"] == "interrupted"
    assert (
        _attempt(tmp_path)["status"] == R.FAILED
        and "interrupted" in _attempt(tmp_path)["reason"]
    )


def test_settle_leaves_a_log_whose_job_still_runs(tmp_path, monkeypatch):
    _running_log(tmp_path, until=0.0)
    monkeypatch.setattr(FR, "_replica", lambda: ME)
    monkeypatch.setattr(FR, "_job_status", lambda job_id: "running")
    assert FR.settle(tmp_path)[0]["status"] == "running"


def test_another_replicas_leased_log_is_never_settled_but_an_expired_one_is(
    tmp_path, monkeypatch
):
    import time

    monkeypatch.setattr(FR, "_replica", lambda: "replica-new")
    monkeypatch.setattr(FR, "_job_status", lambda job_id: None)
    _running_log(tmp_path, until=time.time() + 60)
    assert FR.settle(tmp_path)[0]["status"] == "running"
    _running_log(tmp_path, until=time.time() - 1)
    log = FR.settle(tmp_path)[0]
    assert log["status"] == "interrupted" and "lease expired" in log["verdict"]


def test_the_boot_sweep_settles_an_expired_feedback_run(tmp_path, monkeypatch):
    from services import solve_job_store as store

    monkeypatch.setattr(FR, "_replica", lambda: "replica-new")
    _running_log(tmp_path, until=0.0)
    rows = [
        {"id": uuid.uuid4(), "kind": "chain_feedback", "storage_dir": str(tmp_path)}
    ]
    monkeypatch.setattr(
        store, "load_by_status", lambda st: rows if st == ("running",) else []
    )

    class _Db:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, *a):
            return None

        def commit(self):
            pass

    import db.session as dbs

    monkeypatch.setattr(dbs, "SessionLocal", _Db)
    store.reconcile_on_boot()
    assert S.read(tmp_path)["status"] == "interrupted"


def test_the_polled_read_never_waits_on_the_lock(tmp_path, monkeypatch):
    _running_log(tmp_path)
    monkeypatch.setattr(FR, "_job_status", lambda job_id: None)
    monkeypatch.setattr(FR, "_replica", lambda: ME)
    with FR._LOCK:
        log, checked = FR.settle(tmp_path, wait=False)
        v = FR.view(tmp_path, "o:p", wait=False)
    assert not checked and log["status"] == "running"
    assert v["checked"] is False and v["note"] == FR.COULD_NOT_CHECK


# ── readers map every status (GK B (112) a) ────────────────────────────────


@pytest.mark.parametrize("status", list(FR.STATUS_WORDS))
def test_every_status_has_its_own_words(status):
    out = FR.outcome(status)
    assert out["status"] == status and out["words"] == FR.STATUS_WORDS[status]
    assert out["converged"] is (status == "converged")
    assert out["settled"] is (status != "running")


def test_an_unknown_status_reads_not_converged():
    out = FR.outcome("done")
    assert (
        out["status"] == "unknown"
        and not out["converged"]
        and "not converged" in out["words"]
    )


def test_every_log_status_is_mapped():
    assert set(S.LOG_STATUSES) == set(FR.STATUS_WORDS)


def test_the_view_counts_stages_run_and_flags_earlier_inputs(env, monkeypatch):
    FakeTemplate.plans = [_plan(100.0), _plan(101.0)]
    FakeTemplate.check_results = [_ok(cuts={"pst_rhs_mva": 5.0}), _ok()]
    env.run()
    monkeypatch.setattr(FR, "_active_job", lambda key: None)
    v = FR.view(env.dir, "o:p")
    assert v["run"]["round"] == 2 and v["run"]["of"] == 4
    assert v["run"]["stages_run"] == 4  # two rounds × (plan + RAM check)
    assert v["run"]["from_inputs_at_start"] is False and v["state"]["converged"]


# ── review fixes ───────────────────────────────────────────────────────────


def test_a_converged_run_that_loses_its_lease_at_the_end_leaves_no_running_attempt(
    env, monkeypatch
):
    real_finish = S.finish

    def finish(*a, **kw):
        env.job_state["status"] = (
            "aborted"  # the job stops holding the lease just before the end is written
        )
        return real_finish(*a, **kw)

    monkeypatch.setattr(S, "finish", finish)
    status, _ = env.run()
    log = S.read(env.dir)
    assert log["status"] == "running"  # the end was refused; settle ends it later
    assert "planning" not in (
        study_chain.project_meta.read_key(env.dir, study_chain.META_KEY).get("records")
        or {}
    )
    assert status == "failed" and "not written" in env.job_state["error"]
    settled = FR.settle(env.dir)[0]  # the job is over, so the log and the attempt end
    assert settled["status"] == "interrupted"
    assert _attempt(env.dir)["status"] == R.FAILED


def test_a_late_worker_never_fails_a_later_runs_attempt(env):
    def takeover(s):
        _running_log(env.dir, run_id="run-2", job_id="job-2")
        study_chain.mark_attempt(env.dir, "planning", R.RUNNING)  # run-2's own attempt
        raise RuntimeError("the old worker crashes after the takeover")

    FakeTemplate.during_plan = takeover
    env.run()
    assert S.read(env.dir)["run_id"] == "run-2"
    assert _attempt(env.dir)["status"] == R.RUNNING


def test_the_polled_read_answers_unchecked_when_the_meta_lock_stays_busy(
    tmp_path, monkeypatch
):
    _running_log(tmp_path)
    monkeypatch.setattr(FR, "_replica", lambda: ME)
    monkeypatch.setattr(FR, "_job_status", lambda job_id: None)

    def busy(*a, **kw):
        raise TimeoutError("metadata lock busy")

    monkeypatch.setattr(S, "interrupt", busy)
    log, checked = FR.settle(tmp_path, wait=False)
    assert not checked and log["status"] == "running"
    with pytest.raises(TimeoutError):
        FR.settle(tmp_path, wait=True)


def test_a_sidecar_that_moves_while_the_inputs_resolve_ends_before_any_round(env):
    def resolve(row, sd, n, req, gc):
        (env.dir / "island_cuts.json").write_text('{"moved": true}')
        return {}, {"availability_target": 0.999}

    env.run(resolve=resolve)
    log = S.read(env.dir)
    assert log["status"] == "inputs_changed" and log["rounds"] == []


def test_a_sidecar_change_between_rounds_is_a_change(tmp_path, monkeypatch):
    from services import ic_sensitivity as ics

    monkeypatch.setattr(
        FR,
        "_probe",
        lambda n, k: study_chain.NetworkProbe(FP, None, frozenset({FP})),
    )
    side0 = FR._sidecars(str(tmp_path))
    stamp = ics._saved_stamp(str(tmp_path))
    assert FR.inputs_now("p", "o:p", FP, str(tmp_path), stamp, side0) is None
    (tmp_path / "island_cuts.json").write_text("{}")
    assert (
        FR.inputs_now("p", "o:p", FP, str(tmp_path), stamp, side0) == "inputs_changed"
    )


def test_a_probe_that_raises_ends_unverified_and_keeps_the_saved_round(env):
    FakeTemplate.plans = [_plan(100.0), _plan(101.0)]
    FakeTemplate.check_results = [_ok(cuts={"pst_rhs_mva": 5.0}), _ok()]

    def probe(*a):
        raise OSError("probe failed")

    env.run(probe=probe)
    log = S.read(env.dir)
    assert log["status"] == "inputs_unverified" and [
        r["round"] for r in log["rounds"]
    ] == [1]


def test_the_probe_reads_busy_on_a_real_held_mutation_lock(monkeypatch, tmp_path):
    """K4 with the real context, `_quiet` and `settled_digest_set`: the writer lock held here reads busy at once."""
    from services import ic_sensitivity as ics
    from services.pypsa_service import PyPSAService

    ctx = PyPSAService.build_context()
    ctx.loaded_project = "p"
    monkeypatch.setattr(study_chain, "_resident", lambda name, key: ctx)
    with held_never_waited(ctx):
        out = FR.inputs_now(
            "p", "o:p", FP, str(tmp_path), ics._saved_stamp(str(tmp_path))
        )
    assert out == "inputs_unverified"


# ── guards each on its own (K9) ────────────────────────────────────────────


def test_a_lease_ends_at_its_own_instant(tmp_path, monkeypatch):
    """At ``lease_until`` exactly the worker may no longer write and another process may settle: never both."""
    _running_log(tmp_path, until=50.0)
    monkeypatch.setattr(FR, "_job_status", lambda job_id: "running")
    with pytest.raises(S.FeedbackSuperseded):
        S.save_round(
            tmp_path, "run-1", ROW, lease=FR.lease_for("job-1", ME, lambda: 50.0)
        )
    monkeypatch.setattr(FR, "_replica", lambda: "replica-new")
    assert FR._gone(S.read(tmp_path), tmp_path, clock=lambda: 49.9) is None
    assert "lease expired" in FR._gone(S.read(tmp_path), tmp_path, clock=lambda: 50.0)


def test_a_renewed_lease_outlives_the_one_set_at_the_start(tmp_path, monkeypatch):
    _running_log(tmp_path, until=50.0)
    monkeypatch.setattr(FR, "_job_status", lambda job_id: "running")
    S.renew(tmp_path, "run-1", FR.lease_for("job-1", ME, lambda: 0.0), 90.0)
    S.save_round(tmp_path, "run-1", ROW, lease=FR.lease_for("job-1", ME, lambda: 60.0))
    assert len(S.read(tmp_path)["rounds"]) == 1
    monkeypatch.setattr(FR, "_replica", lambda: "replica-new")
    assert FR._gone(S.read(tmp_path), tmp_path, clock=lambda: 60.0) is None


def test_the_job_status_is_the_queues_own(monkeypatch):
    from services import solve_queue as sq

    known = uuid.uuid4()
    monkeypatch.setattr(
        sq.solve_queue,
        "get_job",
        lambda job_id: {"status": "running"} if job_id == known else None,
    )
    assert FR._job_status(str(known)) == "running"
    assert FR._job_status(str(uuid.uuid4())) is None
    assert FR._job_status(None) is None


@pytest.mark.parametrize("state,word", [(None, "gone"), ("aborted", "aborted")])
def test_an_interrupted_run_names_what_became_of_its_job(
    tmp_path, monkeypatch, state, word
):
    _running_log(tmp_path)
    monkeypatch.setattr(FR, "_replica", lambda: ME)
    monkeypatch.setattr(FR, "_job_status", lambda job_id: state)
    assert f"its job is {word} and" in FR.settle(tmp_path)[0]["verdict"]


@pytest.mark.parametrize(
    "change,active",
    [
        ({}, True),
        ({"status": "running"}, True),
        ({"kind": "solve"}, False),
        ({"project_key": "o:other"}, False),
        ({"status": "completed"}, False),
    ],
)
def test_only_this_projects_unfinished_feedback_job_is_active(
    monkeypatch, change, active
):
    from services import solve_queue as sq

    job = {"kind": "chain_feedback", "project_key": "o:p", "status": "queued", **change}
    monkeypatch.setattr(sq.solve_queue, "list_jobs", lambda: [job])
    assert FR._active_job("o:p") == (job if active else None)


@pytest.mark.parametrize(
    "budget,change,ended",
    [
        (10.0, {}, True),
        (10.0, {"seconds": 10.5}, True),
        (None, {}, False),
        (10.0, {"status": "failed"}, False),
        (10.0, {"seconds": 9.9}, False),
        (10.0, {"seconds": None}, False),
        (10.0, {"verdict": "not converged after 4 rounds"}, False),
        (10.0, {"verdict": None}, False),
    ],
)
def test_budget_ended_needs_every_part(budget, change, ended):
    out = {
        "status": F.NOT_CONVERGED,
        "seconds": 10.0,
        "verdict": "not converged: the 10 s budget ended after round 1",
        **change,
    }
    assert FR._budget_ended(out, budget) is ended


def test_a_project_with_no_readable_save_is_refused_as_unsaved(monkeypatch):
    from services import ic_sensitivity as ics

    for exc in (ics.StepStale("the save moved"), FileNotFoundError("network.nc")):

        def load(sd, name, exc=exc):
            raise exc

        monkeypatch.setattr(ics, "_load_saved", load)
        with pytest.raises(FR.FeedbackRunError) as got:
            FR._load("sd", "p")
        assert got.value.code == "chain_feedback_unsaved"


def test_the_view_reads_a_log_without_its_optional_parts(tmp_path, monkeypatch):
    monkeypatch.setattr(FR, "_active_job", lambda key: None)
    log = {"run_id": "run-1", "status": "aborted"}
    monkeypatch.setattr(S, "read", lambda d: log)
    run = FR.view(tmp_path, "o:p")["run"]
    assert (run["round"], run["of"], run["stages_run"]) == (0, None, 0)
    assert run["rounds"] == [] and run["not_run"] == []
    log.update(rounds=[{"round": 1}], not_run=["dispatch"])
    run = FR.view(tmp_path, "o:p")["run"]
    assert run["stages_run"] == 1 and run["not_run"] == ["dispatch"]


def test_a_sidecar_that_stays_the_same_lets_the_run_converge(env):
    (env.dir / "island_cuts.json").write_text('{"kept": true}')
    env.run()
    assert S.read(env.dir)["status"] == "converged"


def test_a_run_whose_project_is_gone_fails_before_any_round(env, monkeypatch):
    monkeypatch.setattr(FR, "_row", lambda uid: None)
    status, _ = env.run()
    assert status == "failed" and S.read(env.dir) is None


def test_a_run_that_never_planned_leaves_another_planning_attempt_alone(env):
    """The save moved before the run began: no round, so a planning attempt that is running is not this run's."""
    study_chain.mark_attempt(env.dir, "planning", R.RUNNING)
    env.run(fp="fp-later")
    assert S.read(env.dir)["status"] == "inputs_changed"
    assert _attempt(env.dir)["status"] == R.RUNNING


def _probes(*values):
    left = iter(values)
    return lambda *a: next(left)


def test_the_first_reason_to_stop_is_the_one_kept(env):
    env.run(probe=_probes("inputs_changed", "inputs_unverified"))
    assert S.read(env.dir)["status"] == "inputs_changed"


def test_only_a_converged_end_is_read_once_more(env):
    """A change after the last round's check does not rename a run that did not converge."""
    FakeTemplate.check_results = [_ok(cuts={"pst_rhs_mva": 5.0 - k}) for k in range(4)]
    env.run(env.make_job(max_rounds=2), probe=_probes(None, None, "inputs_changed"))
    assert S.read(env.dir)["status"] == "not_converged"


# ── a log from anywhere, and what it may say (security review) ─────────────


@pytest.mark.parametrize(
    "until", [1e18, float("inf"), 10**400, float("nan"), "soon", None]
)
def test_a_lease_no_worker_sets_counts_as_expired(tmp_path, monkeypatch, until):
    monkeypatch.setattr(FR, "_replica", lambda: "replica-new")
    log = {"settings": {"owner_replica_id": "far"}, "lease_until": until}
    assert "lease expired" in FR._gone(log, tmp_path, clock=lambda: 1000.0)
    furthest = 1000.0 + FR.LEASE_S + FR.CLOCK_MARGIN_S
    at = lambda until: FR._gone(  # noqa: E731
        {**log, "lease_until": until}, tmp_path, clock=lambda: 1000.0
    )
    assert at(furthest) is None and at(furthest + 1)


@pytest.mark.parametrize(
    "part",
    [
        {"rounds": 5},
        {"rounds": ["x", None, {}, {"round": True}, {"round": 1, "checks": 3}]},
        {"rounds": [{"round": 1, "cost": float("nan")}]},
        {"settings": "x"},
        {"settings": {"max_rounds": float("inf"), "lease_until": float("inf")}},
        {"run_id": 7},
        {"run_id": None, "verdict": {}, "started_at": 3, "not_run": 4},
        {"status": ["running"]},
        {"extra": float("nan")},
        {"started_at": "2020-01-01T00:00:00"},
        {"rounds": [{"round": 1, "note": "\udfff"}]},
        {"verdict": "\udfff", "not_run": ["\udfff"]},
    ],
)
def test_a_malformed_log_is_read_and_settled_without_its_bad_parts(
    tmp_path, monkeypatch, part
):
    monkeypatch.setattr(FR, "_replica", lambda: "replica-new")
    monkeypatch.setattr(FR, "_active_job", lambda key: None)
    _running_log(tmp_path, owner="far", until=1e18)
    study_chain.project_meta.update_key(
        tmp_path,
        study_chain.META_KEY,
        lambda st: {**st, "feedback": {**st["feedback"], **part}},
    )
    v = FR.view(tmp_path, "o:p")
    json.dumps(v, allow_nan=False, ensure_ascii=False).encode()  # as the route sends it
    assert v["run"]["rounds"] == [] and v["checked"]
    assert not v["state"]["converged"]
    if "status" not in part:
        assert v["state"]["status"] == "interrupted"
    S.start(tmp_path, "run-next")  # nothing in it blocks the next run
    assert S.read(tmp_path)["run_id"] == "run-next"


def test_a_log_of_ours_is_read_as_written(env):
    FakeTemplate.plans = [_plan(100.0), _plan(101.0)]
    FakeTemplate.check_results = [_ok(cuts={"pst_rhs_mva": 5.0}), _ok()]
    env.run()
    stored = study_chain.project_meta.read_key(env.dir, study_chain.META_KEY)
    assert len(stored["feedback"]["rounds"]) == 2
    assert S.read(env.dir) == stored["feedback"]


def test_no_storage_root_is_written_to_the_log_or_the_attempt(env, monkeypatch):
    from settings import get_settings

    secret = f"{get_settings().projects_root}/org-id/project-id/network.nc"

    def fails(state):
        if state["round"] == 2:
            raise FileNotFoundError(2, "No such file", secret)

    FakeTemplate.plans = [_plan(100.0), _plan(101.0)]
    FakeTemplate.check_results = [_ok(cuts={"pst_rhs_mva": 5.0}, source=secret)]
    FakeTemplate.during_plan = fails
    env.run()
    log, attempt = S.read(env.dir), _attempt(env.dir)
    assert log["status"] == "failed" and len(log["rounds"]) == 1
    text = json.dumps([log, attempt])
    assert str(get_settings().projects_root) not in text
    assert "network.nc" in log["verdict"]


def test_a_jobs_error_holds_no_storage_root(env, monkeypatch):
    from settings import get_settings

    root = str(get_settings().projects_root)

    def finish(*a, **kw):
        raise OSError(f"cannot write {root}/org-id/x")

    monkeypatch.setattr(S, "finish", finish)
    status, _ = env.run()
    assert status == "failed" and "cannot write" in env.job_state["error"]
    assert root not in env.job_state["error"]


# ── the gatekeeper's asks: one write, one owner, the last stop, the lease ──


def test_a_live_run_of_another_process_is_never_replaced(env):
    """K3: the queue's one-job rule is this process's own; the log is what another process can see."""
    import time

    _running_log(env.dir, owner="far", until=time.time() + 60, run_id="run-far")
    before = S.read(env.dir)
    status, _ = env.run()
    assert status == "failed" and "still running" in env.job_state["error"]
    assert S.read(env.dir) == before


def test_a_dead_run_of_another_process_is_ended_then_replaced(env):
    _running_log(env.dir, owner="far", until=1.0, run_id="run-far")
    S.begin_attempt(env.dir, "run-far")
    status, _ = env.run(fp="fp-later")  # ends before any round, so before its attempt
    assert status == "completed" and S.read(env.dir)["run_id"] == "run-1"
    assert "interrupted" in _attempt(env.dir)["reason"]


def test_a_view_of_another_processes_run_does_not_state_it_as_fact(
    tmp_path, monkeypatch
):
    import time

    monkeypatch.setattr(FR, "_active_job", lambda key: None)
    _running_log(tmp_path, owner="far", until=time.time() + 60)
    monkeypatch.setattr(FR, "_replica", lambda: ME)
    v = FR.view(tmp_path, "o:p")
    assert v["checked"] is False and v["note"] == FR.OTHER_PROCESS
    _running_log(tmp_path)
    monkeypatch.setattr(FR, "_job_status", lambda job_id: "running")
    v = FR.view(tmp_path, "o:p")
    assert v["checked"] is True and v["note"] is None
    _running_log(tmp_path, owner="far", until=1.0)
    v = FR.view(tmp_path, "o:p")
    assert v["checked"] is True and v["state"]["status"] == "interrupted"


@pytest.mark.parametrize(
    "end", ["not_converged", "failed", "aborted", "budget_ended", "inputs_changed"]
)
def test_the_log_and_its_attempt_end_in_one_write(tmp_path, monkeypatch, end):
    S.start(tmp_path, "run-1")
    S.begin_attempt(tmp_path, "run-1")
    writes = []
    real = study_chain.project_meta.update_key
    monkeypatch.setattr(
        study_chain.project_meta,
        "update_key",
        lambda *a, **kw: writes.append(1) or real(*a, **kw),
    )
    S.finish(tmp_path, "run-1", end, "why it ended")
    assert len(writes) == 1
    att = _attempt(tmp_path)
    assert att["status"] == R.FAILED and "why it ended" in att["reason"]


def test_a_busy_lock_at_the_end_leaves_nothing_running_once_settled(env, monkeypatch):
    real = S.finish

    def busy(*a, **kw):
        raise TimeoutError("metadata lock busy")

    FakeTemplate.check_results = [_ok(cuts={"pst_rhs_mva": 5.0 - k}) for k in range(4)]
    monkeypatch.setattr(S, "finish", busy)
    status, _ = env.run(env.make_job(max_rounds=2))
    monkeypatch.setattr(S, "finish", real)
    assert status == "failed" and "busy" in env.job_state["error"]
    assert S.read(env.dir)["status"] == "running"
    assert _attempt(env.dir)["status"] == R.RUNNING
    env.job_state["status"] = "failed"
    assert FR.settle(env.dir)[0]["status"] == "interrupted"
    assert _attempt(env.dir)["status"] == R.FAILED


def test_the_first_error_is_the_one_reported_when_the_end_is_busy_too(env, monkeypatch):
    def busy(*a, **kw):
        raise TimeoutError("metadata lock busy")

    def boom(s):
        raise RuntimeError("solver crashed")

    monkeypatch.setattr(S, "finish", busy)
    FakeTemplate.during_plan = boom
    env.run()
    assert env.job_state["error"] == "RuntimeError: solver crashed"


def test_an_ending_run_leaves_an_attempt_that_is_not_its_own(tmp_path):
    """(d): another planning run's attempt, begun after this run's, is not failed by this run's end."""
    S.start(tmp_path, "run-1")
    S.begin_attempt(tmp_path, "run-1")
    study_chain._write(
        tmp_path,
        "planning",
        lambda records, attempts, stored: attempts.update(
            planning={**attempts["planning"], "at": "2030-01-01T00:00:00+00:00"}
        ),
    )
    S.finish(tmp_path, "run-1", "failed", "x")
    assert _attempt(tmp_path)["status"] == R.RUNNING


def test_an_attempt_begins_only_under_the_lease(tmp_path, monkeypatch):
    _running_log(tmp_path)
    monkeypatch.setattr(FR, "_job_status", lambda job_id: "aborted")
    with pytest.raises(S.FeedbackSuperseded):
        S.begin_attempt(tmp_path, "run-1", lease=FR.lease_for("job-1", ME, lambda: 0.0))
    assert _attempt(tmp_path) is None


@pytest.mark.parametrize("at_check", [1, 2])
def test_a_stop_during_the_last_input_checks_is_not_lost(env, at_check):
    """The abort route has answered by then: the run ends stopped and writes no plan."""
    stop, calls = threading.Event(), []

    def probe(*a):
        calls.append(1)
        if len(calls) == at_check:
            stop.set()

    status, _ = env.run(stop=stop, probe=probe)
    log = S.read(env.dir)
    assert status == "aborted" and log["status"] == "stopped"
    assert len(log["rounds"]) == 1 and "record" not in log
    assert _attempt(env.dir)["status"] == R.FAILED


def test_a_value_the_fingerprint_leaves_out_ends_the_run(env):
    """F6: the probe sees no change; what the inputs resolve to does."""
    targets = iter([0.999, 0.999, 0.99, 0.99])
    FakeTemplate.plans = [_plan(100.0), _plan(101.0)]
    FakeTemplate.check_results = [_ok(cuts={"pst_rhs_mva": 5.0}), _ok()]
    env.run(resolve=lambda *a: ({}, {"availability_target": next(targets)}))
    log = S.read(env.dir)
    assert log["status"] == "inputs_changed" and len(log["rounds"]) == 2


def test_inputs_that_no_longer_resolve_end_the_run_unverified(env, monkeypatch):
    rows = iter([SimpleNamespace(id="x", name="p"), None])
    monkeypatch.setattr(FR, "_row", lambda uid: next(rows))
    env.run()
    assert S.read(env.dir)["status"] == "inputs_unverified"


def test_the_resolved_digest_covers_the_settings_and_the_inputs():
    from services.solver_service import SolverConfig

    base = FR._resolved_digest(SolverConfig(), {"xr": 10.0})
    assert base == FR._resolved_digest(SolverConfig(), {"xr": 10.0})
    assert base != FR._resolved_digest(SolverConfig(), {"xr": 12.0})
    assert base != FR._resolved_digest(SolverConfig(discount_rate=0.123), {"xr": 10.0})


def test_a_long_run_keeps_its_lease_and_saves_every_round(env, monkeypatch):
    """The run's own clock is the test's, so a slow machine cannot expire the lease: each plan takes three
    quarters of a lease (three leases over the four rounds) and ends once the heartbeat has renewed it."""
    import time

    monkeypatch.setattr(FR, "RENEW_S", 0.05)
    now = [1_000_000.0]

    def long_plan(s):
        now[0] += 0.75 * FR.LEASE_S
        give_up = time.monotonic() + 30  # only a heartbeat that does not renew
        while (
            FR._lease_until(S.read(env.dir)) < now[0] + FR.LEASE_S
            and time.monotonic() < give_up
        ):
            time.sleep(0.01)

    FakeTemplate.plans = [_plan(100.0 + k) for k in range(4)]
    FakeTemplate.check_results = [
        *[_ok(cuts={"pst_rhs_mva": 5.0 - k}) for k in range(3)],
        _ok(),
    ]
    FakeTemplate.during_plan = long_plan
    status, _ = env.run(clock=lambda: now[0])
    log = S.read(env.dir)
    assert status == "completed" and log["status"] == "converged"
    assert len(log["rounds"]) == 4


def test_a_run_that_loses_its_lease_is_stopped(env, monkeypatch):
    monkeypatch.setattr(FR, "RENEW_S", 0.02)
    stopped = []

    def lose(s):
        env.job_state["status"] = "aborted"
        stopped.append(FakeTemplate.seen["stop_event"].wait(10))

    FakeTemplate.during_plan = lose
    status, _ = env.run()
    assert stopped == [True] and status == "failed"


@pytest.mark.parametrize("raises", [False, True])
def test_the_lease_thread_ends_with_the_run(env, raises):
    import time

    def beats():
        return [
            t
            for t in threading.enumerate()
            if t.name == "chain-feedback-lease-run-beat"
        ]

    seen = []

    def during(s):
        seen.extend(beats())
        if raises:
            raise RuntimeError("solver crashed")

    FakeTemplate.during_plan = during
    env.run(env.make_job(run_id="run-beat"))
    assert len(seen) == 1
    end = time.monotonic() + 5
    while beats() and time.monotonic() < end:
        time.sleep(0.01)
    assert beats() == []


@pytest.mark.parametrize(
    "jobs,shown",
    [
        ([], None),
        ([("a", "failed")], "a"),
        ([("a", "failed"), ("b", "completed")], None),
        ([("a", "completed"), ("b", "failed")], "b"),
        ([("logged", "failed")], None),
        ([("a", "failed", {"kind": "solve"})], None),
        ([("a", "failed", {"project_key": "o:other"})], None),
    ],
)
def test_a_job_that_failed_without_a_log_is_shown(monkeypatch, jobs, shown):
    from services import solve_queue as sq

    base = {"kind": "chain_feedback", "project_key": "o:p"}
    rows = [
        {**base, "id": j[0], "status": j[1], **(j[2] if len(j) > 2 else {})}
        for j in jobs
    ]
    monkeypatch.setattr(sq.solve_queue, "list_jobs", lambda: rows)
    got = FR._failed_without_log("o:p", {"settings": {"job_id": "logged"}})
    assert (got or {}).get("id") == shown


# ── the second pass's asks: copies, refused ends, the lease everywhere ─────


def test_a_copied_running_log_ends_in_the_copy_only(env, tmp_path_factory):
    """The copy holds the same log while the source's job runs: whose process owns it does not matter."""
    import shutil
    import time

    copies = [tmp_path_factory.mktemp("copy") for _ in range(2)]

    def during(s):
        for d in copies:
            shutil.copy(env.dir / "metadata.json", d / "metadata.json")
        far = copies[1]
        study_chain.project_meta.update_key(
            far,
            study_chain.META_KEY,
            lambda st: {
                **st,
                "feedback": {
                    **st["feedback"],
                    "lease_until": time.time() + 60,
                    "settings": {
                        **st["feedback"]["settings"],
                        "owner_replica_id": "far",
                    },
                },
            },
        )
        for d in copies:
            assert S.read(d)["status"] == "running"
            assert _attempt(d)["status"] == R.RUNNING
            log = FR.settle(d)[0]
            assert log["status"] == "interrupted" and "copied from" in log["verdict"]
            assert _attempt(d)["status"] == R.FAILED
        assert FR.settle(env.dir)[0]["status"] == "running"

    FakeTemplate.during_plan = during
    status, _ = env.run()
    assert status == "completed" and S.read(env.dir)["status"] == "converged"


def test_the_folder_name_is_the_same_under_another_projects_root(tmp_path, monkeypatch):
    import settings

    names = set()
    for root in (tmp_path / "a", tmp_path / "b"):
        monkeypatch.setattr(
            settings, "get_settings", lambda r=root: SimpleNamespace(projects_root=r)
        )
        names.add(FR._folder(root / "org" / "p"))
        assert FR._folder(root / "org" / "q") not in names
        assert FR._folder(str(root / "org" / "x" / ".." / "p")) in names
    assert len(names) == 1


def test_a_not_converged_run_that_loses_its_lease_at_the_end_fails_the_job(
    env, monkeypatch
):
    real_finish = S.finish

    def finish(*a, **kw):
        env.job_state["status"] = "aborted"
        return real_finish(*a, **kw)

    monkeypatch.setattr(S, "finish", finish)
    FakeTemplate.check_results = [_ok(cuts={"pst_rhs_mva": 5.0 - k}) for k in range(4)]
    status, _ = env.run(env.make_job(max_rounds=2))
    assert status == "failed" and "not written" in env.job_state["error"]
    assert S.read(env.dir)["status"] == "running"
    assert FR.settle(env.dir)[0]["status"] == "interrupted"


def test_the_lease_is_renewed_well_inside_its_length():
    """Two beats may fail before the lease ends."""
    assert FR.RENEW_S * 3 < FR.LEASE_S


def test_a_beat_that_finds_the_lock_busy_tries_again(env, monkeypatch):
    calls = []
    beaten = threading.Event()

    def renew(sd, run_id, lease, until):
        calls.append(until)
        if len(calls) == 1:
            raise TimeoutError("metadata lock busy")
        beaten.set()

    monkeypatch.setattr(FR, "RENEW_S", 0.02)
    monkeypatch.setattr(S, "renew", renew)
    FakeTemplate.during_plan = lambda s: beaten.wait(10)
    status, _ = env.run(clock=lambda: 1000.0)
    assert status == "completed" and len(calls) >= 2
    assert set(calls) == {1000.0 + FR.LEASE_S}


def test_the_beat_ends_after_a_lost_lease(monkeypatch):
    calls = []

    def lost(*a):
        calls.append(1)
        raise S.FeedbackSuperseded("lost")

    monkeypatch.setattr(FR, "RENEW_S", 0.0)
    monkeypatch.setattr(S, "renew", lost)
    stop = threading.Event()
    FR._heartbeat("sd", "run-1", None, threading.Event(), stop, lambda: 0.0)
    assert stop.is_set() and calls == [1]


def _expired(log):
    raise S.FeedbackSuperseded("lease expired")


def test_interrupt_ends_only_the_named_running_run_whose_condition_holds(tmp_path):
    _running_log(tmp_path)
    before = S.read(tmp_path)
    assert S.interrupt(tmp_path, "run-0", "x") is None
    seen = []
    assert (
        S.interrupt(tmp_path, "run-1", "x", when=lambda log: seen.append(log)) is None
    )
    assert seen == [before] and S.read(tmp_path) == before
    out = S.interrupt(tmp_path, "run-1", "why", when=lambda log: True, now="then")
    assert (out["status"], out["verdict"], out["ended_at"]) == (
        "interrupted",
        "why",
        "then",
    )
    assert S.read(tmp_path) == out
    assert S.interrupt(tmp_path, "run-1", "again") is None  # it has ended
    assert S.read(tmp_path) == out
    _running_log(tmp_path)
    assert S.interrupt(tmp_path, "run-1", "why")["ended_at"]


def test_a_run_renewed_just_before_it_would_be_settled_is_left(tmp_path, monkeypatch):
    """`_settle` read an expired lease; the worker renewed it before the locked write, which reads it again."""
    import time

    monkeypatch.setattr(FR, "_replica", lambda: "replica-new")
    _running_log(tmp_path, owner="far", until=1.0)
    S.begin_attempt(tmp_path, "run-1")
    real = S.interrupt

    def renewed_first(*a, **kw):
        S.renew(tmp_path, "run-1", None, time.time() + 60)
        return real(*a, **kw)

    monkeypatch.setattr(S, "interrupt", renewed_first)
    log, _ = FR.settle(tmp_path)
    assert log["status"] == "running"
    assert _attempt(tmp_path)["status"] == R.RUNNING


def test_a_renewal_needs_the_lease(tmp_path):
    _running_log(tmp_path, until=5.0)
    with pytest.raises(S.FeedbackSuperseded):
        S.renew(tmp_path, "run-1", _expired, 99.0)
    assert "lease_until" not in S.read(tmp_path)


@pytest.mark.parametrize("refused", ["round", "failed"])
def test_a_persisted_runs_rounds_and_failed_end_need_the_lease(tmp_path, refused):
    held = {"ok": True}

    def lease(log):
        if not held["ok"]:
            _expired(log)

    def driver(on_round):
        held["ok"] = refused != "round"
        on_round(ROW)
        held["ok"] = False
        raise RuntimeError("crashed")

    want = S.FeedbackSuperseded if refused == "round" else RuntimeError
    with pytest.raises(want):
        S.run_and_persist(
            tmp_path, "run-1", driver, network_fingerprint=FP, lease=lease
        )
    log = S.read(tmp_path)
    assert log["status"] == "running"
    assert len(log["rounds"]) == (0 if refused == "round" else 1)


@pytest.mark.parametrize("what", ["save_round", "finish"])
@pytest.mark.parametrize("busy", [2, 3])
def test_a_round_or_an_end_waits_out_a_slow_writer(tmp_path, monkeypatch, what, busy):
    """Two busy tries are waited out; a third gives up."""
    left = [busy]
    real = getattr(S, what)

    def slow(*a, **kw):
        if left[0]:
            left[0] -= 1
            raise TimeoutError("metadata lock busy")
        return real(*a, **kw)

    monkeypatch.setattr(S, what, slow)

    def driver(on_round):
        on_round(ROW)
        return {"status": "not_converged", "verdict": "x"}

    def go():
        return S.run_and_persist(tmp_path, "run-1", driver, network_fingerprint=FP)

    if busy == 3:
        with pytest.raises(TimeoutError):
            go()
        return
    assert go()["written"] is True
    log = S.read(tmp_path)
    assert log["status"] == "not_converged" and len(log["rounds"]) == 1


def _boot(monkeypatch, rows):
    import db.session as dbs
    from services import solve_job_store as store

    class _Db:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, *a):
            return None

        def commit(self):
            pass

    monkeypatch.setattr(dbs, "SessionLocal", _Db)
    monkeypatch.setattr(
        store, "load_by_status", lambda st: rows if st == ("running",) else []
    )
    return store.reconcile_on_boot()


def test_the_boot_sweep_settles_feedback_rows_only_and_one_failure_stops_no_other(
    monkeypatch,
):
    seen = []

    def settle(sd):
        seen.append(sd)
        if sd == "bad":
            raise OSError("unreadable")

    monkeypatch.setattr(FR, "settle", settle)
    rows = [
        {"id": uuid.uuid4(), "kind": kind, "storage_dir": sd}
        for kind, sd in (
            ("solve", "not-a-run"),
            ("chain_feedback", None),
            ("chain_feedback", "bad"),
            ("chain_feedback", "good"),
        )
    ]
    assert _boot(monkeypatch, rows) == (0, 0)
    assert seen == ["bad", "good"]


def test_a_start_time_without_a_zone_has_no_elapsed_time():
    zone = {
        "started_at": "2020-01-01T00:00:00+00:00",
        "ended_at": "2020-01-01T00:01:30+00:00",
    }
    assert FR._elapsed(zone) == 90.0
    assert FR._elapsed({**zone, "started_at": "2020-01-01T00:00:00"}) is None
    assert FR._elapsed({"started_at": "2020-01-01T00:00:00"}) is None


@pytest.mark.parametrize("plan", [_plan(status="failed"), _plan(cost=None)])
def test_a_plan_that_fails_without_a_raise_fails_the_job_with_its_verdict(env, plan):
    FakeTemplate.plans = [plan]
    status, _ = env.run()
    log = S.read(env.dir)
    assert status == "failed" and log["status"] == "failed"
    assert env.job_state["error"] == log["verdict"].strip()
    assert log["verdict"].startswith("failed: round 1")


def test_a_stop_after_the_last_round_does_not_rename_a_run_that_did_not_converge(env):
    FakeTemplate.check_results = [_ok(cuts={"pst_rhs_mva": 5.0 - k}) for k in range(4)]
    stop = threading.Event()
    status, _ = env.run(
        env.make_job(max_rounds=1), stop=stop, probe=lambda *a: stop.set()
    )
    assert status == "completed" and S.read(env.dir)["status"] == "not_converged"


def test_an_unchecked_view_says_only_that_it_could_not_check(tmp_path, monkeypatch):
    import time

    monkeypatch.setattr(FR, "_active_job", lambda key: None)
    _running_log(tmp_path, owner="far", until=time.time() + 60)
    with FR._LOCK:
        v = FR.view(tmp_path, "o:p", wait=False)
    assert v["checked"] is False and v["note"] == FR.COULD_NOT_CHECK


def test_an_ended_run_of_another_process_is_replaced(env):
    """Its lease still has time left, but the run is over."""
    import time

    _running_log(env.dir, owner="far", until=time.time() + 60, run_id="run-far")
    S.finish(env.dir, "run-far", "not_converged", "x")
    status, _ = env.run()
    assert status == "completed" and S.read(env.dir)["run_id"] == "run-1"


def test_a_project_without_a_log_has_nothing_to_interrupt(tmp_path):
    assert S.interrupt(tmp_path, "run-1", "x") is None
    assert S.read(tmp_path) is None


def test_the_good_parts_of_a_malformed_log_are_kept(tmp_path):
    _running_log(tmp_path)
    study_chain.project_meta.update_key(
        tmp_path,
        study_chain.META_KEY,
        lambda st: {
            **st,
            "feedback": {
                **st["feedback"],
                "rounds": [ROW, {"round": 2, "cost": float("nan")}],
                "settings": {"max_rounds": 4, "budget_s": float("inf")},
            },
        },
    )
    log = S.read(tmp_path)
    assert log["rounds"] == [ROW] and log["settings"] == {"max_rounds": 4}


@pytest.mark.parametrize("lock_held", [True, False])
def test_an_edit_the_pollers_cache_has_not_seen_is_never_unchanged(
    monkeypatch, tmp_path, lock_held
):
    """K4: the cache is warm (`start` and the polls fill it), then a REST edit writes under the lock; its revision
    moves only after its response. Held, the probe is unverified; let go, it reads the edit."""
    from services import ic_sensitivity as ics
    from services.pypsa_service import PyPSAService
    from tests.conftest import build_network

    ctx = PyPSAService.build_context()
    ctx.network, ctx.loaded_project = build_network(), "p"
    monkeypatch.setattr(study_chain, "_resident", lambda name, key: ctx)
    bound = study_chain.network_probe("p", "o:p").fingerprint
    stamp = ics._saved_stamp(str(tmp_path))

    def now():
        return FR.inputs_now("p", "o:p", bound, str(tmp_path), stamp)

    assert bound and now() is None
    wrote, let_go = threading.Event(), threading.Event()

    def edit():
        with ctx.mutation_lock:
            ctx.network.generators.loc[ctx.network.generators.index[0], "p_nom"] = 517.0
            wrote.set()
            if lock_held:
                let_go.wait(10)

    editor = threading.Thread(target=edit)
    editor.start()
    try:
        assert wrote.wait(10)
        if not lock_held:
            editor.join(10)
        assert study_chain.network_probe("p", "o:p").fingerprint == bound
        assert now() == ("inputs_unverified" if lock_held else "inputs_changed")
    finally:
        let_go.set()
        editor.join(10)
    assert ctx.mutation_lock.acquire(blocking=False)  # the probe let it go
    ctx.mutation_lock.release()


def test_a_project_whose_inputs_cannot_be_hashed_is_unverified(monkeypatch, tmp_path):
    ctx = SimpleNamespace(
        mutation_lock=threading.Lock(), write_epoch=SimpleNamespace(value=0)
    )
    monkeypatch.setattr(study_chain, "_resident", lambda name, key: ctx)
    monkeypatch.setattr(FR, "_fingerprint", lambda c: (None, frozenset()))
    assert FR._probe("p", "o:p").note == study_chain.NO_FINGERPRINT
    assert not ctx.mutation_lock.locked()


@pytest.mark.parametrize("what", ["begin_attempt", "finish"])
def test_the_attempt_and_a_failed_end_wait_out_a_slow_writer_too(
    env, monkeypatch, what
):
    left = [2]
    real = getattr(S, what)

    def slow(*a, **kw):
        if left[0]:
            left[0] -= 1
            raise TimeoutError("metadata lock busy")
        return real(*a, **kw)

    def boom(s):
        raise RuntimeError("solver crashed")

    monkeypatch.setattr(S, what, slow)
    FakeTemplate.during_plan = boom
    env.run()
    log = S.read(env.dir)
    assert log["status"] == "failed" and "solver crashed" in log["verdict"]
    assert _attempt(env.dir)["status"] == R.FAILED
