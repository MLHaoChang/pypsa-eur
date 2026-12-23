"""``parallel.run_apart``: one long calculation in a process of its own."""

import multiprocessing
import os
import threading
import time

import pytest

from gridspine.static import parallel


def _counts(n, *, should_stop, step):
    for i in range(n):
        step(i, os.getpid())
    return {"n": n, "pid": os.getpid()}


def _waits(*, should_stop, step):
    step(0, os.getpid())
    while not should_stop():
        time.sleep(0.05)
    raise parallel.Stopped


def _refuses(*, should_stop):
    raise ValueError("no such cable")


class _Stuck(Exception):
    def __init__(self, a, b):
        super().__init__(f"{a} and {b}")


def _refuses_oddly(*, should_stop):
    raise _Stuck("x", "y")


def _dies(*, should_stop):
    os._exit(3)


def _double(_context, x):
    return 2 * x


def _uses_workers(*, should_stop):
    return parallel.ordered_map(
        _double, [1, 2, 3], dict, n_workers=2, should_stop=should_stop
    )


def _never():
    return False


def _left():
    return [p for p in multiprocessing.active_children() if "Spawn" in type(p).__name__]


def test_the_result_and_the_steps_come_back_from_another_process():
    told = []
    out = parallel.run_apart(
        _counts, 3, should_stop=_never, tells={"step": lambda i, pid: told.append(i)}
    )
    assert out["n"] == 3 and out["pid"] != os.getpid() and told == [0, 1, 2]
    assert _left() == []


def test_a_stop_is_asked_here_and_ends_it():
    stop, pids = threading.Event(), []

    def step(_i, pid):
        pids.append(pid)
        stop.set()

    with pytest.raises(parallel.Stopped):
        parallel.run_apart(_waits, should_stop=stop.is_set, tells={"step": step})
    with pytest.raises(OSError):
        os.kill(pids[0], 0)


@pytest.mark.parametrize(
    "fn, error, words",
    [
        (_refuses, ValueError, "no such cable"),
        (_refuses_oddly, RuntimeError, "_Stuck: x and y"),
        (_dies, parallel.BrokenProcessPool, "exit code 3"),
    ],
)
def test_a_failure_is_raised_here_with_its_words(fn, error, words):
    with pytest.raises(error, match=words):
        parallel.run_apart(fn, should_stop=_never)
    assert _left() == []


def test_it_may_start_workers_of_its_own():
    assert parallel.run_apart(_uses_workers, should_stop=_never) == [2, 4, 6]


def test_a_frozen_app_runs_it_in_the_caller(monkeypatch):
    monkeypatch.setattr(parallel.sys, "frozen", True, raising=False)
    out = parallel.run_apart(
        _counts, 1, should_stop=_never, tells={"step": lambda *a: None}
    )
    assert out["pid"] == os.getpid()
