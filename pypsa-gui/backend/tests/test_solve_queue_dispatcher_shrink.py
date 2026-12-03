"""A test that raised `MAX_CONCURRENT_SOLVES` must not leave extra dispatcher
threads behind for later tests.

`_ensure_dispatcher_locked` only tops the pool up, so a cap raised for one test
left a second dispatcher alive for the rest of the worker's run. Two dispatchers
pop the queue concurrently, so FIFO start order is lost: the OJ-34 journey saw
"Gas 70" claim the only slot before "Load 150" and timed out in CI shard 2.
`reset_for_tests` (run before every test) now retires the surplus.
"""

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
