"""One time limit for all solves of a run."""

from __future__ import annotations

import inspect
import queue
import threading

import pypsa
import pytest

from services import solver_service
from services.adequacy import sizing_loop_runner
from services.solver import run_deadline
from services.solver.run_deadline import LONGEST_S, left, one_run


@pytest.fixture
def clock(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(run_deadline, "_now", lambda: now[0])
    return now


def test_the_outermost_run_sets_the_end(clock):
    assert left() == float("inf")
    with one_run(100.0):
        clock[0] = 30.0
        with one_run(1000.0):
            assert left() == 70.0
        assert left() == 70.0
        clock[0] = 130.0
        assert left() == 0.0
    assert left() == float("inf")


def test_a_function_is_a_run_each_time_it_is_called(clock):
    @one_run()
    def solve():
        clock[0] += 10.0
        return left()

    assert solve() == solve() == LONGEST_S - 10.0


def test_a_failed_run_leaves_no_end_behind(clock):
    with pytest.raises(KeyboardInterrupt), one_run(5.0):
        raise KeyboardInterrupt
    assert left() == float("inf")


def test_another_thread_has_its_own(clock):
    seen = []
    with one_run(5.0):
        worker = threading.Thread(target=lambda: seen.append(left()))
        worker.start()
        worker.join()
    assert seen == [float("inf")]


def test_the_apps_run_has_a_limit_and_leaves_none_behind(monkeypatch):
    seen = []

    def stop(*_args):
        seen.append(left())
        raise ValueError("no more is needed")

    monkeypatch.setattr(solver_service, "build_lp_chain", stop)
    status, _condition = solver_service.run_simulation(
        solver_service.SolverConfig(),
        pypsa.Network(),
        threading.Lock(),
        threading.Event(),
        queue.SimpleQueue(),
    )
    assert status == "error"
    assert 0 < seen[0] <= LONGEST_S
    assert left() == float("inf")


def test_the_sizing_loop_has_a_limit():
    run = sizing_loop_runner.run_sizing
    assert inspect.unwrap(run) is not run
