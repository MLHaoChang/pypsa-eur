"""The joint optimisation (MILP) of the campus electrical study as a
background job (plan C12).

The MILP takes minutes on a real site, so the panel runs it as a job, in
the repo's report-job shape: one at a time, the others waiting, a record the status route
serves, a stop event the loop honours between iterations.

What is checked here:
* starting answers a running record and refuses a second job (409) of the
  project; another project's waits its turn;
* a finished campus run starts it; without a fresh one the start queues one;
* the job writes into ``campus_electrical/run_milp/`` and never touches the
  least-cost files in ``run/``;
* cancel ends the job as "cancelled", keeping its best result;
* ``get_state`` carries the job and its results, stale once the least-cost
  inputs it was based on change;
* a failed job leaves no results and frees the slot.

Most tests replace the engine (``ce._milp_engine``) by a fake that runs the
real least-cost pick and calls ``progress`` and ``should_stop`` like the
loop, so they run in seconds. One test runs the real MILP on the mini hub.
"""
import hashlib
import shutil
import threading
import time

import pandas as pd
import pytest
import yaml
from fastapi import HTTPException

from services import campus_electrical_service as ce
from services import project_registry
from tests.test_campus_electrical_service import hub_network, user_and_db  # noqa: F401
from db.models import User  # noqa: F401

SETTINGS = {"k": 1, "pf": 0.95}


@pytest.fixture
def hub(user_and_db):  # noqa: F811
    db, user = user_and_db
    row = project_registry.create_root(db, user, "Milp Hub")
    hub_network(priced=True).export_to_netcdf(str(project_registry.ensure_project_dir(row) / "network.nc"))
    ce.draft(row)
    return row


@pytest.fixture
def other_hub(user_and_db):  # noqa: F811
    db, user = user_and_db
    row = project_registry.create_root(db, user, "Other Hub")
    hub_network(priced=True).export_to_netcdf(str(project_registry.ensure_project_dir(row) / "network.nc"))
    ce.draft(row)
    return row


@pytest.fixture(autouse=True)
def _clean_slot():
    yield
    waiting, ce._MILP_WAITING[:] = list(ce._MILP_WAITING), []
    for rec in [*ce._MILP_JOBS.values(), *waiting, *filter(None, [ce._MILP_SLOT["active"]])]:
        if rec.get("stop_event") is not None:
            rec["stop_event"].set()
        t = rec.get("thread")
        if t is not None:
            t.join(timeout=60)
    ce._MILP_JOBS.clear()
    ce._MILP_SLOT["active"] = None
    lock = ce._netcdf_lock()
    free = lock.acquire(blocking=False)
    if free:
        lock.release()
    assert free, "a job left the NetCDF lock held"


class FakeEngine:
    """The MILP loop's contract, fast: the real least-cost pick writes C8's
    files, then ``iterations`` rows of history are reported, one per
    ``step`` the test releases. ``should_stop`` is asked before each
    iteration after the warm start, as the loop asks it."""

    def __init__(self, iterations=3, fail=False, pick=True):
        self.iterations, self.fail, self.pick = iterations, fail, pick      # pick=False: no least-cost pick, only the loop
        self.step = threading.Semaphore(0)
        self.calls = []
        self.netcdf_free = None

    def __call__(self, run_dir, library, *, progress, should_stop, **kw):
        from gridspine.drivers import campus_study as cs
        self.calls.append({"run_dir": run_dir, "library": library, **kw})
        lock = ce._netcdf_lock()
        self.netcdf_free = lock.acquire(blocking=False)
        if self.netcdf_free:
            lock.release()
        out = cs.invest_campus(run_dir, library, **kw) if self.pick else {}
        c8 = float(out["cost"]["annualised_eur_per_a"].sum()) if self.pick else 1000.0
        rows, stop = [], "converged"
        for i in range(self.iterations):
            if i > 0:
                assert self.step.acquire(timeout=30), "the test never released the step"
                if should_stop():
                    stop = "cancelled"
                    break
            if self.fail and i == 1:
                raise RuntimeError("the MILP solver gave up")
            # the trial's own cost is not the best so far: the record must carry the best
            rows.append({"iteration": i, "cost": c8 - i + 0.5, "feasible": True, "accepted": True})
            progress(i, 20, {"cost": c8 - i + 0.5, "feasible": True, "accepted": True, "best_cost": c8 - i,
                             "c8_cost": c8, "delta": 1.0, "choice": "x"})
        best = c8 - (len(rows) - 1)
        (run_dir / cs.MILP_HISTORY_CSV).write_text(pd.DataFrame(rows).to_csv(index=False))
        (run_dir / cs.MILP_COMPARISON_CSV).write_text(pd.DataFrame([
            {"need": "transformer X", "c8_choice": "1 x A", "milp_choice": "1 x B",
             "c8_annualised_eur_per_a": c8, "milp_annualised_eur_per_a": best}]).to_csv(index=False))
        fallback = None if best < c8 else "no AC-feasible point is cheaper than C8's"
        out.update(fallback=fallback, summary={
            "method": "milp", "hours_rule": "every-hour-1", "hours_total": 12, "hours_judged": 12, "fallback": fallback is not None, "reason": fallback or "", "stop": stop,
            "c8_cost": c8, "milp_cost": best, "c8_feasible": True, "iterations": len(rows) - 1})
        return out


def start(project, settings):
    """The campus study first, when it is not there and fresh: the job no longer makes it."""
    try:
        s = ce._settings(settings, ce.profiles(project), project)
        if s["invest"] and not ce._least_cost_fresh(project, ce.campus_dir(project), s):
            ce.run(project, settings)
    except HTTPException:
        pass                                    # the start itself must refuse it
    return ce.start_milp_job(project, settings)


def record_of(project):
    return ce._MILP_JOBS[ce._milp_key(project)]


def wait_until(cond, timeout=60.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return
        time.sleep(0.02)
    raise AssertionError("timed out")


def finish(project, engine=None, steps=10):
    if engine is not None:
        for _ in range(steps):
            engine.step.release()
    record_of(project)["thread"].join(timeout=120)
    assert not record_of(project)["thread"].is_alive()


def digests(d):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(d.iterdir()) if p.is_file()}


# ── start, status, the one-job slot ─────────────────────────────────────────

def test_start_answers_a_running_record_without_the_thread_or_the_event(hub, monkeypatch):
    engine = FakeEngine()
    monkeypatch.setattr(ce, "_milp_engine", engine)
    rec = start(hub, SETTINGS)
    assert rec["state"] == "running" and rec["started_at"] > 0 and rec["finished_at"] is None
    assert {"iteration", "max_iter", "best_cost", "c8_cost", "message"} <= set(rec)
    assert "thread" not in rec and "stop_event" not in rec
    lc = ce.get_state(hub)["results"]["investment"]
    c8 = sum(r["annualised_eur_per_a"] for r in lc if r["status"] in ("chosen", "kept"))
    assert rec["c8_cost"] == pytest.approx(c8)
    wait_until(lambda: record_of(hub)["iteration"] == 0)
    status = ce.milp_job_status(hub)
    assert status["state"] == "running" and status["iteration"] == 0 and status["max_iter"] == 20
    assert status["best_cost"] == pytest.approx(c8)
    assert "thread" not in status and "stop_event" not in status
    engine.step.release()
    wait_until(lambda: record_of(hub)["iteration"] == 1)
    assert ce.milp_job_status(hub)["best_cost"] == pytest.approx(c8 - 1)
    finish(hub, engine)
    done = ce.milp_job_status(hub)
    assert done["state"] == "done" and done["finished_at"] >= done["started_at"]
    assert done["iteration"] == 2 and done["best_cost"] == pytest.approx(c8 - 2) and done["stop"] == "converged"


def test_the_status_of_a_project_that_never_ran_the_job_is_none(hub):
    assert ce.milp_job_status(hub) is None
    assert ce.get_state(hub)["milp"] == {"status": None, "results": None, "stale": False}


def test_a_second_job_of_a_project_is_refused_and_another_projects_waits_its_turn(hub, other_hub, monkeypatch, quick):
    engine = FakeEngine()
    monkeypatch.setattr(ce, "_milp_engine", engine)
    start(hub, SETTINGS)
    with pytest.raises(HTTPException) as exc:
        start(hub, SETTINGS)
    assert exc.value.status_code == 409 and "already running" in exc.value.detail
    waiting = start(other_hub, SETTINGS)
    assert (waiting["state"], waiting["place"]) == ("queued", 1)
    assert waiting["message"] == "waiting for another optimisation, place 1 in the queue"
    assert hub.name not in str(waiting) and hub.name not in str(ce.get_milp(other_hub))    # no other project's name
    with pytest.raises(HTTPException) as exc:
        start(other_hub, SETTINGS)
    assert exc.value.status_code == 409 and hub.name not in exc.value.detail
    assert len(engine.calls) == 1
    finish(hub, engine)
    wait_until(lambda: ce.milp_job_status(other_hub)["state"] == "running")
    assert "place" not in ce.milp_job_status(other_hub)
    finish(other_hub, engine)
    assert ce.milp_job_status(other_hub)["state"] == "done"
    assert ce.milp_job_status(hub)["state"] == "done"                        # each project keeps its own record


# ── the queue: started by the campus run, one at a time ─────────────────────

#: Stages of the campus run that the joint optimisation reads nothing from.
SCREENS = ("_harmonic_scan", "_harmonic_filter", "_psse_bundles", "_powerfactory_bundles", "_harmonic_emission",
           "_voltage_stability", "_voltage_control", "_dips_restart", "_ssti_screens", "_planning", "_strength")


@pytest.fixture
def quick(monkeypatch):
    """The campus run without its later screens."""
    for name in SCREENS:
        monkeypatch.setattr(ce, name, lambda *a, **k: None)


def campus_run(project, settings=SETTINGS):
    """A campus run as the solve queue makes it, up to the joint optimisation it starts."""
    ce.run(project, settings)
    ce._milp_after_run(project)


def test_a_finished_campus_run_starts_the_joint_optimisation_and_one_without_purchases_does_not(hub, monkeypatch, quick):
    engine = FakeEngine(iterations=1, pick=False)
    monkeypatch.setattr(ce, "_milp_engine", engine)
    campus_run(hub, {**SETTINGS, "invest": False})
    assert ce.milp_job_status(hub) is None
    campus_run(hub)
    finish(hub)
    assert ce.milp_job_status(hub)["state"] == "done"
    assert ce.get_milp(hub)["stale"] is False


@pytest.mark.parametrize("ending", ["done", "failed", "cancelled", "deleted"])
def test_the_next_one_starts_after_every_ending(hub, other_hub, monkeypatch, quick, ending):
    engine = FakeEngine(fail=ending == "failed", pick=False)
    monkeypatch.setattr(ce, "_milp_engine", engine)
    start(hub, SETTINGS)
    wait_until(lambda: record_of(hub)["iteration"] == 0)
    first = record_of(hub)
    start(other_hub, SETTINGS)
    if ending == "cancelled":
        ce.cancel_milp_job(hub)
    if ending == "deleted":
        shutil.rmtree(ce.campus_dir(hub))
    for _ in range(10):
        engine.step.release()
    wait_until(lambda: len(engine.calls) == 2)
    first["thread"].join(timeout=60)
    assert first["state"] == ("cancelled" if ending == "deleted" else ending)
    engine.fail = False
    if ending == "deleted":
        assert first["message"] == ce.MILP_GONE
        assert not (project_registry.project_dir(hub) / ce.SUBDIR).exists()                # no folder comes back


def test_two_endings_at_the_same_moment_start_one(hub, other_hub, monkeypatch, quick):
    engine = FakeEngine(pick=False)
    monkeypatch.setattr(ce, "_milp_engine", engine)
    ce.run(hub, SETTINGS)
    ce.run(other_hub, SETTINGS)
    with monkeypatch.context() as m:
        m.setattr(ce, "_next_milp", lambda: None)
        ce._queue_milp(hub, ce._settings(SETTINGS, ce.profiles(hub), hub))
        ce._queue_milp(other_hub, ce._settings(SETTINGS, ce.profiles(other_hub), other_hub))
    gate = threading.Barrier(8)

    def end():
        gate.wait()
        ce._next_milp()

    threads = [threading.Thread(target=end) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert [record_of(p)["state"] for p in (hub, other_hub)] == ["running", "queued"]
    finish(hub, engine)
    wait_until(lambda: record_of(other_hub)["thread"] is not None)
    finish(other_hub, engine)


def test_a_waiting_one_is_cancelled_at_once_and_never_runs(hub, other_hub, monkeypatch, quick):
    engine = FakeEngine(pick=False)
    monkeypatch.setattr(ce, "_milp_engine", engine)
    start(hub, SETTINGS)
    start(other_hub, SETTINGS)
    assert ce.cancel_milp_job(other_hub)["state"] == "cancelled"
    status = ce.milp_job_status(other_hub)
    assert (status["state"], status["message"]) == ("cancelled", "cancelled before it started")
    finish(hub, engine)
    assert len(engine.calls) == 1 and ce._MILP_WAITING == []


def test_a_new_campus_run_ends_the_old_optimisation_which_never_writes_over_the_new_one(hub, monkeypatch, quick):
    engine = FakeEngine(pick=False)
    monkeypatch.setattr(ce, "_milp_engine", engine)
    campus_run(hub)
    wait_until(lambda: record_of(hub)["iteration"] == 0)
    old = record_of(hub)
    campus_run(hub, {**SETTINGS, "k": 2})                                 # the old thread still holds run_milp/
    new = record_of(hub)
    assert new is not old and (old["state"], new["state"]) == ("running", "queued")
    assert old["message"] == "cancelled: the campus study was run again"
    assert len(engine.calls) == 1
    for _ in range(10):
        engine.step.release()
    wait_until(lambda: new["state"] == "done")
    assert old["state"] == "cancelled" and record_of(hub) is new
    res = ce.get_milp(hub)
    assert res["stale"] is False and res["status"]["settings"]["k"] == 2


def test_a_campus_run_that_fails_before_its_sizing_leaves_the_optimisation_running(hub, monkeypatch, quick):
    """One that fails while it buys has replaced the sizing, so the earlier job ends with it."""
    engine = FakeEngine(pick=False)
    monkeypatch.setattr(ce, "_milp_engine", engine)
    campus_run(hub)
    wait_until(lambda: record_of(hub)["iteration"] == 0)
    def refused(*a, **k):
        raise ce.ContractError("no")

    with monkeypatch.context() as m:
        m.setattr(ce.cs, "prepare_campus", refused)
        with pytest.raises(HTTPException):
            ce.run(hub, {**SETTINGS, "k": 2})
    assert ce._milp_open(record_of(hub))
    finish(hub, engine)
    assert record_of(hub)["state"] == "done" and ce.get_milp(hub)["stale"] is False


def test_a_waiting_one_whose_campus_study_changed_is_out_of_date_and_runs_nothing(hub, other_hub, monkeypatch, quick):
    engine = FakeEngine(pick=False)
    monkeypatch.setattr(ce, "_milp_engine", engine)
    start(hub, SETTINGS)
    start(other_hub, SETTINGS)
    spec = yaml.safe_load(ce.get_state(other_hub)["campus_yaml"])
    spec["campus"]["pcc"]["sk_max_mva"]["value"] = 2500.0
    ce.save_campus(other_hub, yaml.safe_dump(spec))
    monkeypatch.setattr(ce, "run", lambda *a, **k: pytest.fail("a waiting job never makes the campus run"))
    finish(hub, engine)
    wait_until(lambda: ce.milp_job_status(other_hub)["state"] == "out_of_date")
    assert ce.milp_job_status(other_hub)["message"] == ce.MILP_OUTDATED
    assert len(engine.calls) == 1 and ce._MILP_SLOT["active"] is None


def test_a_waiting_one_whose_project_is_deleted_ends_and_no_folder_comes_back(hub, other_hub, monkeypatch, quick):
    engine = FakeEngine(pick=False)
    monkeypatch.setattr(ce, "_milp_engine", engine)
    start(hub, SETTINGS)
    start(other_hub, SETTINGS)
    waiting, folder = record_of(other_hub), project_registry.project_dir(other_hub)
    shutil.rmtree(folder)
    finish(hub, engine)
    wait_until(lambda: waiting["finished_at"] is not None)
    assert (waiting["state"], waiting["message"]) == ("cancelled", ce.MILP_GONE)
    assert not folder.exists() and len(engine.calls) == 1


def test_a_start_without_a_fresh_campus_study_queues_the_study(hub, monkeypatch, quick):
    asked = []
    monkeypatch.setattr(ce, "enqueue_run", lambda p, s, u: asked.append((p.name, s, u)) or {"id": "j1", "status": "queued"})
    out = ce.start_milp_job(hub, SETTINGS, "the user")
    assert asked == [("Milp Hub", SETTINGS, "the user")]
    assert out["state"] == "queued" and out["run_job"]["id"] == "j1" and "campus study runs first" in out["message"]
    assert ce.milp_job_status(hub) is None and ce._MILP_WAITING == []


def test_the_job_refuses_settings_that_do_not_invest_and_bad_settings(hub, monkeypatch):
    monkeypatch.setattr(ce, "_milp_engine", FakeEngine())
    for bad, match in (({"invest": False}, "invest"), ({"k": 0}, "k"), ({"profile": "nowhere"}, "nowhere")):
        with pytest.raises(HTTPException) as exc:
            start(hub, {**SETTINGS, **bad})
        assert exc.value.status_code == 422 and match in exc.value.detail
    assert ce.milp_job_status(hub) is None and ce._MILP_SLOT["active"] is None


def test_a_failed_least_cost_run_frees_the_slot_and_leaves_no_record(hub, monkeypatch):
    monkeypatch.setattr(ce, "_milp_engine", FakeEngine())
    (ce.campus_dir(hub) / ce.CAMPUS_FILE).unlink()
    with pytest.raises(HTTPException) as exc:
        start(hub, SETTINGS)
    assert exc.value.status_code == 422
    assert ce.milp_job_status(hub) is None and ce._MILP_SLOT["active"] is None


# ── the least-cost run first, then a separate run directory ─────────────────

def test_the_least_cost_run_is_made_first_when_there_is_none(hub, monkeypatch):
    engine = FakeEngine(iterations=1)
    monkeypatch.setattr(ce, "_milp_engine", engine)
    assert ce.get_state(hub)["results"] is None
    start(hub, SETTINGS)
    state = ce.get_state(hub)
    assert state["results"]["investment"] and state["settings"]["pf"] == 0.95
    finish(hub, engine)


def test_the_summary_is_written_whole_never_truncated_in_place(hub, monkeypatch):
    # The summary marks a finished job (_milp_results reads it while the job may
    # be writing it): a truncate-then-write lets a status poll read "" mid-write.
    from pathlib import Path

    from services import atomic_io

    atomic, real_atomic = [], atomic_io.atomic_write_text
    monkeypatch.setattr(atomic_io, "atomic_write_text", lambda path, text, *a, **k: (
        atomic.append(Path(path).name), real_atomic(path, text, *a, **k))[1])
    real_write = Path.write_text

    def write_text(self, *a, **k):
        assert self.name != ce.MILP_SUMMARY_FILE, "the summary must not be truncated in place"
        return real_write(self, *a, **k)

    monkeypatch.setattr(Path, "write_text", write_text)
    engine = FakeEngine(iterations=1)
    monkeypatch.setattr(ce, "_milp_engine", engine)
    start(hub, SETTINGS)
    finish(hub, engine)
    assert record_of(hub)["state"] == "done"
    assert ce.MILP_SUMMARY_FILE in atomic


def test_a_fresh_least_cost_run_with_the_same_settings_is_reused_and_otherwise_rerun(hub, monkeypatch):
    ce.run(hub, SETTINGS)
    runs = []
    real_run = ce.run
    monkeypatch.setattr(ce, "run", lambda p, s: runs.append(s) or real_run(p, s))
    for settings, expect in ((SETTINGS, 0), ({**SETTINGS, "margin": 0.3}, 1)):
        engine = FakeEngine(iterations=1)
        monkeypatch.setattr(ce, "_milp_engine", engine)
        start(hub, settings)
        finish(hub, engine)
        assert len(runs) == expect, settings
    # a stale least-cost run is run again, even with the same settings
    spec = yaml.safe_load(ce.get_state(hub)["campus_yaml"])
    spec["campus"]["pcc"]["sk_max_mva"]["value"] = 2500.0
    ce.save_campus(hub, yaml.safe_dump(spec))
    engine = FakeEngine(iterations=1)
    monkeypatch.setattr(ce, "_milp_engine", engine)
    start(hub, {**SETTINGS, "margin": 0.3})
    finish(hub, engine)
    assert len(runs) == 2


def test_the_job_writes_into_run_milp_and_never_touches_the_least_cost_files(hub, monkeypatch):
    from gridspine.drivers import campus_study as cs
    ce.run(hub, SETTINGS)
    run = ce.campus_dir(hub) / "run"
    before = digests(run)
    engine = FakeEngine()
    monkeypatch.setattr(ce, "_milp_engine", engine)
    start(hub, SETTINGS)
    finish(hub, engine)
    assert digests(run) == before
    milp = ce.campus_dir(hub) / ce.MILP_SUBDIR
    assert engine.calls[0]["run_dir"] == milp
    for name in (cs.INVESTMENT_CSV, cs.COST_CSV, cs.COMPLIANCE_INVESTED_CSV, cs.MILP_HISTORY_CSV,
                 cs.MILP_COMPARISON_CSV, ce.MILP_SUMMARY_FILE):
        assert (milp / name).is_file(), name
    # the MILP buys from the library the least-cost run used, with its settings
    assert engine.calls[0]["library"] == milp / ce.USED_LIBRARY_FILE
    assert (milp / ce.USED_LIBRARY_FILE).read_bytes() == (run / ce.USED_LIBRARY_FILE).read_bytes()
    kw = engine.calls[0]
    assert kw["pf"] == 0.95 and kw["profile"] == "eu_rfg_dcc_ce" and kw["pcc_switchgear"] is True
    assert kw["pcc_tap_control"] == "campus"
    assert kw["criteria"].margin == 0.2 and kw["criteria"].n_minus_1 is True
    assert engine.netcdf_free is True                         # the thread never holds the NetCDF lock


def test_the_operator_owned_pcc_switchgear_setting_reaches_the_milp(hub, monkeypatch):
    engine = FakeEngine(iterations=1)
    monkeypatch.setattr(ce, "_milp_engine", engine)
    start(hub, {**SETTINGS, "pcc_switchgear_by_operator": True})
    finish(hub, engine)
    assert engine.calls[0]["pcc_switchgear"] is False


def test_who_moves_the_pcc_taps_reaches_the_milp(hub, monkeypatch):
    engine = FakeEngine(iterations=1)
    monkeypatch.setattr(ce, "_milp_engine", engine)
    start(hub, {**SETTINGS, "pcc_tap_control": "grid_operator"})
    finish(hub, engine)
    assert engine.calls[0]["pcc_tap_control"] == "grid_operator"


# ── cancel ──────────────────────────────────────────────────────────────────

def test_cancel_ends_the_job_as_cancelled_and_keeps_its_best_result(hub, monkeypatch):
    engine = FakeEngine(iterations=5)
    monkeypatch.setattr(ce, "_milp_engine", engine)
    start(hub, SETTINGS)
    engine.step.release()
    wait_until(lambda: record_of(hub)["iteration"] == 1)
    out = ce.cancel_milp_job(hub)
    assert out == {"state": "running", "cancelling": True}
    finish(hub, engine, steps=1)
    status = ce.milp_job_status(hub)
    assert status["state"] == "cancelled" and status["stop"] == "cancelled" and status["iteration"] == 1
    milp = ce.get_state(hub)["milp"]
    assert milp["results"]["stop"] == "cancelled"
    assert milp["results"]["summary"]["iterations"] == 1
    c8 = milp["results"]["summary"]["c8_cost"]
    assert milp["results"]["summary"]["milp_cost"] == pytest.approx(c8 - 1)         # the best so far
    assert [r["iteration"] for r in milp["results"]["history"]] == [0, 1]
    assert ce.cancel_milp_job(hub) == {"state": "cancelled", "cancelling": False}  # idempotent once ended


def test_cancel_without_a_job_is_404(hub):
    with pytest.raises(HTTPException) as exc:
        ce.cancel_milp_job(hub)
    assert exc.value.status_code == 404


def test_a_failed_job_leaves_no_results_and_frees_the_slot(hub, monkeypatch):
    engine = FakeEngine(fail=True)
    monkeypatch.setattr(ce, "_milp_engine", engine)
    start(hub, SETTINGS)
    finish(hub, engine)
    status = ce.milp_job_status(hub)
    assert status["state"] == "failed" and "gave up" in status["error"]
    assert ce.get_state(hub)["milp"]["results"] is None
    from gridspine.drivers import campus_study as cs
    milp = ce.campus_dir(hub) / ce.MILP_SUBDIR
    assert not (milp / cs.INVESTMENT_CSV).exists() and not (milp / cs.COST_CSV).exists()   # no half a result
    engine2 = FakeEngine(iterations=1)
    monkeypatch.setattr(ce, "_milp_engine", engine2)
    assert start(hub, SETTINGS)["state"] == "running"
    finish(hub)


def test_a_new_job_clears_the_previous_results_until_it_has_its_own(hub, monkeypatch):
    engine = FakeEngine(iterations=1)
    monkeypatch.setattr(ce, "_milp_engine", engine)
    start(hub, SETTINGS)
    finish(hub)
    assert ce.get_state(hub)["milp"]["results"] is not None
    engine2 = FakeEngine(iterations=3)
    monkeypatch.setattr(ce, "_milp_engine", engine2)
    start(hub, SETTINGS)
    assert ce.get_state(hub)["milp"]["results"] is None
    finish(hub, engine2)
    assert ce.get_state(hub)["milp"]["results"]["summary"]["iterations"] == 2


# ── the state: results beside the least-cost ones, and staleness ────────────

def test_the_state_carries_the_milp_results_beside_the_least_cost_ones(hub, monkeypatch):
    engine = FakeEngine()
    monkeypatch.setattr(ce, "_milp_engine", engine)
    start(hub, SETTINGS)
    running = ce.get_state(hub)["milp"]
    assert running["status"]["state"] == "running" and running["results"] is None
    finish(hub, engine)
    state = ce.get_state(hub)
    m = state["milp"]
    assert m["status"]["state"] == "done" and m["stale"] is False
    res = m["results"]
    assert set(res) == {"investment", "cost", "compliance_invested", "history", "comparison", "summary",
                        "fallback", "stop", "taps", "tap_positions", "tap_hours_moved"}
    assert (res["tap_positions"], res["tap_hours_moved"]) == (0, 0)
    assert res["taps"] == []             # plan C15: the tap table, empty: the drafted hub has no tap data
    assert res["investment"] and res["cost"] and res["compliance_invested"]
    assert [r["iteration"] for r in res["history"]] == [0, 1, 2]
    assert res["comparison"][0]["milp_choice"] == "1 x B"
    assert res["fallback"] is None and res["stop"] == "converged"
    assert res["summary"]["milp_cost"] == pytest.approx(res["summary"]["c8_cost"] - 2)
    # the least-cost results are still the least-cost run's
    assert state["results"]["investment"] == ce._read_csv(ce.campus_dir(hub) / "run" / "campus_investment.csv")


def test_a_fallback_reaches_the_state_with_its_reason(hub, monkeypatch):
    engine = FakeEngine(iterations=1)
    monkeypatch.setattr(ce, "_milp_engine", engine)
    start(hub, SETTINGS)
    finish(hub)
    res = ce.get_state(hub)["milp"]["results"]
    assert res["fallback"] == "no AC-feasible point is cheaper than C8's" and res["summary"]["fallback"] is True


@pytest.fixture
def milp_done(hub, monkeypatch):
    engine = FakeEngine(iterations=1)
    monkeypatch.setattr(ce, "_milp_engine", engine)
    start(hub, SETTINGS)
    finish(hub)
    assert ce.get_state(hub)["milp"]["stale"] is False
    return hub


def test_the_milp_turns_stale_when_the_campus_changes(milp_done):
    spec = yaml.safe_load(ce.get_state(milp_done)["campus_yaml"])
    spec["campus"]["pcc"]["sk_max_mva"]["value"] = 2500.0
    ce.save_campus(milp_done, yaml.safe_dump(spec))
    assert ce.get_state(milp_done)["milp"]["stale"] is True


def test_the_milp_turns_stale_when_the_library_changes(milp_done):
    from tests.test_campus_electrical_service import library_with, scaled_capex
    ce.save_library(milp_done, library_with(scaled_capex(2.0)))
    assert ce.get_state(milp_done)["milp"]["stale"] is True


def test_the_milp_turns_stale_when_the_least_cost_run_is_made_again_with_other_settings(milp_done):
    ce.run(milp_done, {**SETTINGS, "margin": 0.3})
    state = ce.get_state(milp_done)
    assert state["stale"] is False and state["milp"]["stale"] is True


def test_the_milp_stays_fresh_when_the_least_cost_run_is_made_again_alike(milp_done):
    ce.run(milp_done, SETTINGS)
    assert ce.get_state(milp_done)["milp"]["stale"] is False


def test_the_milp_turns_stale_when_the_least_cost_run_is_made_again_alike_on_another_library(milp_done):
    """The least-cost run is fresh again (made on the new library) and its
    settings are the job's: only the files the job was made from tell that
    the MILP bought from another library."""
    from tests.test_campus_electrical_service import library_with, scaled_capex
    ce.save_library(milp_done, library_with(scaled_capex(2.0)))
    ce.run(milp_done, SETTINGS)
    state = ce.get_state(milp_done)
    assert state["stale"] is False and state["milp"]["stale"] is True


def test_the_milp_turns_stale_when_its_basis_is_missing(milp_done):
    (ce.campus_dir(milp_done) / ce.MILP_SUBDIR / ce.MILP_BASIS_FILE).unlink()
    assert ce.get_state(milp_done)["milp"]["stale"] is True


def test_the_milp_job_refuses_a_project_of_another_kind(user_and_db):  # noqa: F811
    import uuid
    from db.models import Project
    from services import gridspine_service as gs
    db, user = user_and_db
    created = gs.create_study(db, user, "Planning Study", config={"hours": 24, "k": 1, "window": 24, "overlap": 0})
    study = db.get(Project, uuid.UUID(created["id"]))
    for action in (lambda p: start(p, {}), ce.milp_job_status, ce.cancel_milp_job):
        with pytest.raises(HTTPException) as exc:
            action(study)
        assert exc.value.status_code == 409


# ── one real MILP on the mini hub ───────────────────────────────────────────

def test_the_real_milp_runs_as_a_job_on_the_mini_hub(hub):
    t0 = time.time()
    rec = start(hub, SETTINGS)
    assert rec["state"] == "running"
    record_of(hub)["thread"].join(timeout=240)
    elapsed = time.time() - t0
    status = ce.milp_job_status(hub)
    assert status["state"] == "done", status
    res = ce.get_state(hub)["milp"]["results"]
    assert res["stop"] in ("converged", "stalled", "delta_floor", "max_iter")
    assert res["history"][0]["iteration"] == 0 and status["iteration"] == res["history"][-1]["iteration"]
    assert res["summary"]["milp_cost"] <= res["summary"]["c8_cost"] + 1e-6
    # the default profile sets no Q band and no power-factor limit: those rows are unknown, never pass
    new = [r for r in res["compliance_invested"] if r["check"] in ("pcc_q_band", "pcc_power_factor")]
    assert len(new) == 2 and {r["status_with_measures"] for r in new} == {"unknown"}
    judged = [r for r in res["compliance_invested"] if r not in new]
    assert set(r["status_with_measures"] for r in judged) <= {"pass", "not_rated"}
    print(f"\nreal MILP job on the mini hub: {elapsed:.1f} s, {status['iteration']} iteration(s), stop {res['stop']}")


# ── the copilot's read (campus_get_milp) ────────────────────────────────────

def test_the_copilots_read_carries_the_status_the_summary_and_the_caveats(hub, monkeypatch):
    empty = ce.get_milp(hub)
    assert empty["status"] is None and empty["summary"] is None and empty["stale"] is False
    engine = FakeEngine(iterations=2)
    monkeypatch.setattr(ce, "_milp_engine", engine)
    start(hub, SETTINGS)
    finish(hub, engine)
    out = ce.get_milp(hub)
    assert out["status"]["state"] == "done" and "thread" not in out["status"]
    assert out["summary"]["iterations"] == 1 and out["stop"] == "converged" and out["fallback"] is None
    assert out["comparison"][0]["milp_choice"] == "1 x B" and out["stale"] is False
    assert any("inverter" in n for n in out["notes"]) and any("reference values, not quotes" in n for n in out["notes"])
