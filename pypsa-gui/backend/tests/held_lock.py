"""
Hold a lock on another thread, for a test of code that must not wait for it.

No time limit on the code under test: it passes by answering while the holder
still holds. Code that waits for the lock only gets it once the holder gives up,
which fails the test.
"""

from __future__ import annotations

import contextlib
import contextvars
import threading

#: Not a speed limit: how long the holder lasts when the code under test waits.
HANG_GUARD_S = 60.0


@contextlib.contextmanager
def held_elsewhere(lock):
    """Hold ``lock`` (any context manager) on another thread for the body."""
    held, release, gave_up = threading.Event(), threading.Event(), threading.Event()

    def hold():
        with lock:
            held.set()
            if not release.wait(HANG_GUARD_S):
                gave_up.set()  # set while still holding, so no race with a waiter

    ctx = contextvars.copy_context()
    thread = threading.Thread(target=lambda: ctx.run(hold), daemon=True)
    thread.start()
    assert held.wait(HANG_GUARD_S), "the holder never got the lock"
    try:
        yield
    finally:
        release.set()
        thread.join(HANG_GUARD_S)
    assert not gave_up.is_set(), "waited for the lock holder"
