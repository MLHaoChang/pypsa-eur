# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""One run of an integrated design around a stand-in engine: what it leaves in the project, however it ends."""

import dataclasses
import json
import shutil
import threading
import time
import types

import pytest

from services import study_chain
from services.integrated_design import contracts as C
from services.integrated_design import inputs, job, store
from services.study_chain import record as R
from tests import test_integrated_design_contracts as made
from tests.test_integrated_design_store import FILES, NOW, PINS, RESULT, _run

STEPS = R.DESIGN.stages
NEXT = dataclasses.replace(RESULT, money_year=2030)


@pytest.fixture
def proj(tmp_path):
    folder = tmp_path / "p"
    folder.mkdir()
    (folder / "metadata.json").write_text(json.dumps({"name": "p"}))
    return folder


@pytest.fixture(autouse=True)
def taken(monkeypatch):
    """The private folders that the runs were given."""
    folders = []

    def take(ctx, project_dir, into):
        (into / "campus.json").write_text("{}")
        folders.append(into)
        return types.SimpleNamespace(
            network_fingerprint="net-a", files=FILES, pins=PINS
        )

    monkeypatch.setattr(inputs, "take", take)
    return folders


def engine(proj, result=NEXT, at=None, do=lambda _run: None, **more):
    """Walks through the steps, and calls ``do`` in the step ``at``."""

    def design(taken, folder, goal, run):
        for step in STEPS:
            run.begin(step)
            if step == at:
                do(run)
        return job.Finished(result, **more)

    return design


def execute(proj, engine, stop=None, goal=made.GOAL, **kw):
    kw.setdefault("may_write", lambda: True)
    stop = stop or threading.Event()
    return job.execute(lambda: None, proj, lambda *_: goal, engine, stop, **kw)


def raising(exc):
    def do(_run):
        raise exc

    return do


def reasons(proj):
    return {s: a["reason"] for s, a in store.read(proj, NOW).attempts.items()}


def test_a_run_stores_its_result_and_tells_where_it_is(proj, taken):
    told = []
    walk = engine(proj, at="upgrade", do=lambda run: run.progress(3, 70))
    assert execute(proj, walk, told=told.append) == job.COMPLETED
    found = store.read(proj, NOW)
    assert (found.state, found.result, found.attempts) == (store.CURRENT, NEXT, {})
    P = job.Progress
    begun = [P("baseline"), P("upgrade"), P("upgrade", 3, 70), P("compliance")]
    begun.append(P("compliance", storing=True))
    assert list(dict.fromkeys(told)) == begun
    assert taken and not any(f.exists() for f in taken)


@pytest.mark.parametrize("at", STEPS)
@pytest.mark.parametrize(
    "exc,ended,why",
    [
        (job.Stopped(), job.ABORTED, job.STOPPED),
        (job.Refused("No load."), job.FAILED, "No load."),
        (inputs.NotReadable("busy"), job.FAILED, "Busy. Start the run again."),
        (RuntimeError("secret path"), job.FAILED, job.CRASHED),
    ],
)
def test_a_run_without_a_result_leaves_the_last_one(proj, taken, at, exc, ended, why):
    _run(proj)
    assert execute(proj, engine(proj, at=at, do=raising(exc))) == ended
    found = store.read(proj, NOW)
    assert (found.state, found.result) == (store.CURRENT, RESULT)
    begun = STEPS[: STEPS.index(at) + 1]
    assert reasons(proj) == dict.fromkeys(begun, why)
    assert not any(f.exists() for f in taken)


def test_a_stop_is_seen_at_the_next_step_and_before_the_result_is_stored(proj):
    for at in STEPS:
        stop = threading.Event()
        walk = engine(proj, at=at, do=lambda _run, stop=stop: stop.set())
        assert execute(proj, walk, stop) == job.ABORTED
        assert list(reasons(proj)) == list(STEPS[: STEPS.index(at) + 1])
        assert store.read(proj, NOW).result is None


def test_who_may_no_longer_write_stores_nothing(proj):
    may, seen = [True, False], []
    ended = execute(proj, engine(proj, do=seen.append), may_write=lambda: may.pop(0))
    assert ended == job.FAILED and not may
    assert store.read(proj, NOW).result is None
    assert set(reasons(proj).values()) == {job.NO_WRITE}


def test_a_run_refused_before_its_first_step_says_why_there(proj):
    store.mark_attempt(proj, "upgrade", R.FAILED, reason="the run before it")
    assert execute(proj, None, may_write=lambda: False) == job.FAILED
    assert reasons(proj) == {"baseline": job.NO_WRITE}


def test_a_goal_no_engine_fills_is_refused_by_name(proj):
    goal = C.Goal(C.LIFETIME_COST, made.GOAL.targets)
    with pytest.raises(job.Refused, match="lowest lifetime cost"):
        job.refuse(goal)
    job.refuse(made.GOAL)
    assert execute(proj, None, goal=goal) == job.FAILED
    assert "lowest lifetime cost" in reasons(proj)["baseline"]


@pytest.mark.parametrize("what", ["folder", "file"])
def test_a_project_deleted_during_the_run_does_not_come_back(proj, what):
    def gone(_run):
        shutil.rmtree(proj)
        if what == "file":
            proj.mkdir()

    assert execute(proj, engine(proj, at="compliance", do=gone)) == job.FAILED
    assert not (proj / "metadata.json").exists()


def test_a_limit_changed_during_the_run_leaves_the_last_result_current(
    proj, monkeypatch
):
    _run(proj)
    read = study_chain.stage_limits

    def change(_run):
        """The availability is set with the goal, in the solver settings."""

        def other(folder, step):
            return {k: {**v, "value": 0.5} for k, v in read(folder, step).items()}

        monkeypatch.setattr(study_chain, "stage_limits", other)

    before = json.loads((proj / "metadata.json").read_text())["study_chain"]["design"]
    assert execute(proj, engine(proj, at="compliance", do=change)) == job.FAILED
    after = json.loads((proj / "metadata.json").read_text())["study_chain"]["design"]
    assert after["records"] == before["records"]
    assert reasons(proj) == dict.fromkeys(STEPS, job.LIMITS_CHANGED)


def test_a_step_the_engine_left_out_is_recorded_as_such(proj):
    walk = engine(proj, left_out={"compliance": "no grid code"})
    assert execute(proj, walk) == job.COMPLETED
    meta = json.loads((proj / "metadata.json").read_text())
    got = meta["study_chain"]["design"]["records"]["compliance"]
    assert (got["status"], got["reason"]) == (R.SKIPPED, "no grid code")
    assert store.read(proj, NOW).state == store.CURRENT


def test_a_result_too_large_to_store_leaves_the_last_one_current(proj, monkeypatch):
    _run(proj)
    monkeypatch.setattr(job, "NEVER_MORE_BYTES", 10)
    assert execute(proj, engine(proj)) == job.FAILED
    assert store.read(proj, NOW).state == store.CURRENT
    assert all("too large" in why for why in reasons(proj).values())


def test_a_run_cut_off_by_a_restart_reads_failed_and_says_so(proj):
    _run(proj)
    store.mark_attempt(proj, "baseline", R.RUNNING)
    store.mark_attempt(proj, "upgrade", R.RUNNING)
    before = (proj / "metadata.json").read_text()
    assert job.settle(proj, alive=lambda: True)
    assert (proj / "metadata.json").read_text() == before
    assert not job.settle(proj, alive=lambda: False)
    assert reasons(proj) == dict.fromkeys(STEPS[:2], job.CUT_OFF)
    assert store.read(proj, NOW).state == store.CURRENT
    # Settled once: the next read writes nothing.
    before = (proj / "metadata.json").read_text()
    assert not job.settle(proj, alive=lambda: False)
    assert (proj / "metadata.json").read_text() == before


@pytest.mark.parametrize("status,why", [(R.FAILED, "its own"), (R.RUNNING, None)])
def test_settle_leaves_a_step_that_changed_after_it_looked(proj, status, why):
    store.mark_attempt(proj, "baseline", R.RUNNING)
    old = R.build_attempt(status, reason=why) | {"at": "2026-01-01T00:00:00+00:00"}

    def meanwhile():
        meta = json.loads((proj / "metadata.json").read_text())
        meta["study_chain"]["design"]["attempts"]["baseline"] = old
        (proj / "metadata.json").write_text(json.dumps(meta))
        return False

    assert not job.settle(proj, alive=meanwhile)
    assert store.read(proj, NOW).attempts == {"baseline": old}


def test_a_project_without_a_design_is_not_written(proj):
    before = (proj / "metadata.json").read_text()
    assert not job.settle(proj, alive=lambda: False)
    assert (proj / "metadata.json").read_text() == before


def test_the_run_has_the_campus_file_of_the_project_as_it_was_at_the_start(proj):
    """Without one it runs all the same: every other test here."""
    path = proj / "campus_electrical" / "campus_input.yaml"
    path.parent.mkdir()
    path.write_text("campus: 1")
    seen = []

    def engine(_taken, folder, _goal, _run):
        path.write_text("campus: 2")
        seen.append((folder / "campus_electrical" / "campus_input.yaml").read_text())
        raise job.Refused("far enough")

    execute(proj, engine)
    assert seen == ["campus: 1"]


class Endless:
    """A solve that ends only when it is interrupted, as the solver's own thread does."""

    def __init__(self):
        self.there, self.given_up = threading.Event(), False

    def __call__(self, *a, **kw):
        self.there.set()
        until = time.monotonic() + 30
        while time.monotonic() < until:
            time.sleep(0.02)
        self.given_up = True


@pytest.fixture
def endless(monkeypatch):
    from pypsa.optimization.optimize import OptimizationAccessor

    solve = Endless()
    monkeypatch.setattr(OptimizationAccessor, "__call__", lambda _self, *a, **kw: solve(*a, **kw))  # fmt: skip
    return solve


def solving(taken, folder, goal, run):
    """An engine whose first step is one real solve."""
    import pypsa

    from services.integrated_design import normal_operation
    from services.solver_service import SolverConfig

    run.begin("baseline")
    n = pypsa.Network()
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=1.0)
    n.add("Generator", "g", bus="b", p_nom=2.0)
    normal_operation.dispatch(n, SolverConfig(), folder, stop=run.stop)
    raise AssertionError("the solve gave an answer")


def test_a_stop_ends_the_solve_under_way(proj, endless):
    _run(proj)
    stop = threading.Event()
    threading.Thread(target=lambda: endless.there.wait(60) and stop.set()).start()
    assert execute(proj, solving, stop) == job.ABORTED
    assert endless.there.is_set() and not endless.given_up
    assert reasons(proj) == {"baseline": job.STOPPED}
    assert store.read(proj, NOW).result == RESULT


def test_a_run_ends_after_its_longest_time_also_in_a_solve(proj, endless, monkeypatch):
    _run(proj)
    monkeypatch.setattr(job, "LONGEST_S", 3.6)
    assert execute(proj, solving) == job.FAILED
    assert endless.there.is_set() and not endless.given_up
    assert reasons(proj) == {"baseline": job.TOO_LONG.format(hours=0.001)}
    assert store.read(proj, NOW).result == RESULT


def test_the_time_limit_lets_go_of_a_run_that_ended(proj, monkeypatch):
    limits = []

    class Limit(threading.Timer):
        def __init__(self, *given):
            super().__init__(*given)
            limits.append(self)

    monkeypatch.setattr(threading, "Timer", Limit)
    monkeypatch.setattr(job, "_keep", lambda *a: None)
    stop = threading.Event()
    assert execute(proj, engine(proj), stop) == job.COMPLETED
    (limit,) = limits
    # The limit of a whole run is hours away, so only a cancel ends the wait for it.
    assert limit.interval == job.LONGEST_S and limit.finished.is_set()
    assert not stop.is_set()


def test_a_stop_of_the_user_is_no_time_limit(proj):
    run = job.Run(proj, threading.Event(), lambda _p: None)
    run.stop.set()
    run.end()
    assert not run.too_long


LONG = "a very long reason " * 300_000
HALF = "half a \ud800 character"


@pytest.mark.parametrize("reason, told", [
    (LONG, lambda x: x.startswith("a very long reason") and x.endswith("…")),
    (HALF, lambda x: x == job.NO_REASON),
    ("line\none   and two", lambda x: x == "line one and two"),
])  # fmt: skip
def test_what_a_run_says_is_short_and_can_be_sent(proj, reason, told):
    def refused(*_a):
        raise job.Refused(reason)

    assert execute(proj, refused) == job.FAILED
    (said,) = {a["reason"] for a in job.attempts(proj).values()}
    assert told(said) and len(said) <= job.MOST_REASON
    said.encode()
    assert (proj / "metadata.json").stat().st_size < 10_000


@pytest.mark.parametrize("reason", [LONG, HALF])
def test_what_a_project_from_elsewhere_holds_is_cleaned_when_it_is_read(proj, reason):
    store.mark_attempt(proj, "upgrade", R.FAILED, reason="x")
    path = proj / "metadata.json"
    meta = json.loads(path.read_text())
    meta["study_chain"]["design"]["attempts"]["upgrade"] = {
        "status": "failed", "reason": reason, "at": "2026-12-24\ud80010:00:00+00:00",
    }  # fmt: skip
    path.write_text(json.dumps(meta))
    (found,) = job.attempts(proj).values()
    assert found["at"] == "2026-12-24T10:00:00+00:00"
    assert len(json.dumps(found, ensure_ascii=False).encode()) < 1_000


def test_a_step_cut_off_is_settled_however_its_time_is_written(proj):
    store.mark_attempt(proj, "upgrade", R.RUNNING)
    path = proj / "metadata.json"
    meta = json.loads(path.read_text())
    meta["study_chain"]["design"]["attempts"]["upgrade"]["at"] = "2026-12-24 10:00:00"
    path.write_text(json.dumps(meta))
    assert job.settle(proj, lambda: False) is False
    assert reasons(proj) == {"upgrade": job.CUT_OFF}
