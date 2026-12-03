"""A test that raised `MAX_CONCURRENT_SOLVES` must not leave extra dispatcher
threads behind for later tests.

`_ensure_dispatcher_locked` only tops the pool up, so a cap raised for one test
left a second dispatcher alive for the rest of the worker's run. Two dispatchers
pop the queue concurrently, so FIFO start order is lost: the OJ-34 journey saw
"Gas 70" claim the only slot before "Load 150" and timed out in CI shard 2.
`reset_for_tests` (run before every test) now retires the surplus.
"""

import threading
import time

from services import solve_queue as SQ


def _alive(queue):
    return [t for t in queue._dispatchers if t.is_alive()]


def test_reset_retires_dispatchers_beyond_the_cap(monkeypatch):
    # Own queue, not the module singleton: jobs leaked by earlier tests on
    # this xdist worker run on the singleton's dispatchers and would block
    # their retirement.
    queue = SQ.SolveQueue()
    queue.reset_for_tests()
    monkeypatch.setattr(SQ, "MAX_CONCURRENT_SOLVES", 2)
    with queue._lock:
        queue._ensure_dispatcher_locked()
    assert len(_alive(queue)) == 2

    monkeypatch.setattr(SQ, "MAX_CONCURRENT_SOLVES", 1)
    queue.reset_for_tests()

    deadline = time.monotonic() + 5
    while len(_alive(queue)) > 1 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert len(_alive(queue)) == 1
    queue.reset_for_tests()


def test_reset_snapshots_running_ids_under_the_lock():
    queue = SQ.SolveQueue()

    class _LockedSet(set):
        def __iter__(self):
            assert queue._lock.locked(), "_running_ids iterated without _lock"
            return super().__iter__()

    queue._running_ids = _LockedSet()
    queue.reset_for_tests()


def test_retire_timeout_warns_with_running_job_ids(monkeypatch, caplog):
    queue = SQ.SolveQueue()
    queue.reset_for_tests()
    monkeypatch.setattr(SQ, "_RESET_JOIN_TIMEOUT_S", 0.05)
    monkeypatch.setattr(SQ, "MAX_CONCURRENT_SOLVES", 1)
    # Two stand-in dispatchers that never pop a sentinel, cap 1.
    stop = threading.Event()
    stuck = [threading.Thread(target=stop.wait, daemon=True) for _ in range(2)]
    for t in stuck:
        t.start()
    queue._dispatchers.extend(stuck)
    try:
        with caplog.at_level("WARNING"):
            queue._retire_surplus_dispatchers_for_tests(["job-a", "job-b"])
    finally:
        stop.set()
        for t in stuck:
            t.join(1)
    assert "job-a, job-b" in caplog.text
