"""
Hold a lock on another thread, for a test of code that must not wait for it.

No time limit on the code under test, in either helper.

``held_never_waited``: for code that may only TRY the lock. Any waiting
``acquire``, with or without a time limit, is recorded, refused and fails the
test.

``held_elsewhere``: for code that may wait a short, set time. It passes by
answering while the holder still holds; code that waits the holder out fails.
"""

from __future__ import annotations

import contextlib
import contextvars
import threading

import pytest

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


class _TryOnly:
    """The lock as the code under test sees it while it is held elsewhere."""

    def __init__(self, lock):
        self.real = lock
        self.armed = False
        self.waits = []

    def acquire(self, blocking=True, timeout=-1):
        if self.armed and blocking:
            self.waits.append(timeout)
            return False
        return self.real.acquire(blocking, timeout)

    def release(self):
        self.real.release()

    def __enter__(self):
        if not self.acquire():
            raise AssertionError("waited for a held lock (`with`)")
        return self

    def __exit__(self, *exc):
        self.release()

    def __getattr__(self, name):
        return getattr(self.real, name)


@contextlib.contextmanager
def held_never_waited(owner, attr="mutation_lock"):
    """Hold ``owner.<attr>`` on another thread; no one may wait for it."""
    lock = _TryOnly(getattr(owner, attr))
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(owner, attr, lock)
        with held_elsewhere(lock.real):
            lock.armed = True
            try:
                yield
            finally:
                lock.armed = False
    # Recorded, not only refused: the code under test may swallow the refusal.
    assert not lock.waits, f"waited for a held lock, timeout(s) {lock.waits}"
