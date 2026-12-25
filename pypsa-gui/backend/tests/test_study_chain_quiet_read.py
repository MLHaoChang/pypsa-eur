"""``study_chain.quiet_read``: a page read waits for the network to hold still,
up to one second in all, on a fake clock."""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from services import study_chain as S


class Clock:
    """Stands in for ``time`` in the module: ``sleep`` moves ``monotonic``."""

    def __init__(self, on_sleep=lambda clock: None):
        self.now = 100.0
        self.sleeps = 0
        self.on_sleep = on_sleep

    def monotonic(self) -> float:
        return self.now

    def sleep(self, s: float) -> None:
        self.sleeps += 1
        self.now += s
        self.on_sleep(self)


def _ctx():
    return SimpleNamespace(
        write_epoch=SimpleNamespace(value=0), mutation_lock=threading.Lock()
    )


def _clock(monkeypatch, on_sleep=lambda clock: None) -> Clock:
    clock = Clock(on_sleep)
    monkeypatch.setattr(S, "time", clock)
    return clock


def test_a_lock_let_go_within_the_bound_is_read(monkeypatch):
    ctx = _ctx()
    ctx.mutation_lock.acquire()

    def let_go(clock):
        if clock.sleeps == 30:  # 0.6 s in
            ctx.mutation_lock.release()

    _clock(monkeypatch, let_go)
    assert S.quiet_read(ctx, lambda: "read") == "read"


def test_a_lock_held_past_the_bound_is_busy_at_the_bound(monkeypatch):
    ctx = _ctx()
    ctx.mutation_lock.acquire()
    clock = _clock(monkeypatch)
    with pytest.raises(S.NetworkBusy):
        S.quiet_read(ctx, lambda: "read")
    assert S.QUIET_WAIT_S == 1.0
    assert 1.0 <= clock.now - 100.0 < 1.1


def test_a_write_landing_mid_read_is_read_again(monkeypatch):
    ctx = _ctx()
    _clock(monkeypatch)
    seen = []

    def read():
        seen.append(ctx.write_epoch.value)
        if len(seen) == 1:
            ctx.write_epoch.value = 2
        return ctx.write_epoch.value, len(seen)

    assert S.quiet_read(ctx, read) == (2, 2)


def test_writes_that_never_stop_are_busy_never_served(monkeypatch):
    ctx = _ctx()
    clock = _clock(monkeypatch)

    def read():
        ctx.write_epoch.value += 2
        return "half changed"

    with pytest.raises(S.NetworkBusy):
        S.quiet_read(ctx, read)
    assert clock.now - 100.0 < 1.1


def test_a_read_longer_than_the_bound_is_still_read_again(monkeypatch):
    ctx = _ctx()
    clock = _clock(monkeypatch)
    calls = []

    def read():
        calls.append(1)
        clock.now += 5
        if len(calls) == 1:
            ctx.write_epoch.value = 2
        return len(calls)

    assert S.quiet_read(ctx, read) == 2


def test_an_edit_holding_the_lock_after_the_read_is_read_again(monkeypatch):
    """A REST edit moves no epoch: a lock found held after the read is never
    waited out and the first answer served."""
    ctx = _ctx()
    calls = []

    def let_go(clock):
        if ctx.mutation_lock.locked():
            ctx.mutation_lock.release()

    _clock(monkeypatch, let_go)

    def read():
        calls.append(1)
        if len(calls) == 1:
            ctx.mutation_lock.acquire()
        return len(calls)

    assert S.quiet_read(ctx, read) == 2


def test_the_reads_own_error_is_raised_at_once(monkeypatch):
    ctx = _ctx()
    clock = _clock(monkeypatch)
    calls = []

    def read():
        calls.append(1)
        raise ValueError("unreadable")

    with pytest.raises(ValueError, match="unreadable"):
        S.quiet_read(ctx, read)
    assert (len(calls), clock.sleeps) == (1, 0)


def test_an_error_from_a_network_changed_under_the_read_is_retried(monkeypatch):
    ctx = _ctx()
    _clock(monkeypatch)
    calls = []

    def read():
        calls.append(1)
        if len(calls) == 1:
            ctx.write_epoch.value = 2
            raise KeyError("half changed")
        return "read"

    assert S.quiet_read(ctx, read) == "read"


def test_a_running_solve_is_busy_without_the_wait(monkeypatch):
    ctx = _ctx()
    ctx.mutation_lock.acquire()
    ctx.solver_state_lock = threading.Lock()
    ctx.solver_state = {"thread": SimpleNamespace(is_alive=lambda: True)}
    clock = _clock(monkeypatch)
    with pytest.raises(S.NetworkBusy):
        S.quiet_read(ctx, lambda: "read")
    assert clock.sleeps == 0


def test_a_thread_that_holds_the_lock_never_sleeps_on_it(monkeypatch):
    ctx = _ctx()
    ctx.mutation_lock = threading.RLock()
    clock = _clock(monkeypatch)
    with ctx.mutation_lock, pytest.raises(S.NetworkBusy):
        S.quiet_read(ctx, lambda: "read")
    assert clock.sleeps == 0


@pytest.mark.parametrize("lock", [threading.Lock(), threading.RLock()])
def test_a_lock_another_thread_holds_is_waited_for_with_no_solve(monkeypatch, lock):
    """An idle solver and a lock held elsewhere (the context's own is an
    ``RLock``): the read waits."""
    ctx = _ctx()
    ctx.mutation_lock = lock
    ctx.solver_state_lock = threading.Lock()
    ctx.solver_state = {"thread": None}
    taken, free = threading.Event(), threading.Event()

    def neighbour():
        with lock:
            taken.set()
            free.wait()

    t = threading.Thread(target=neighbour)
    t.start()
    taken.wait()

    def let_go(clock):
        free.set()
        t.join()

    clock = _clock(monkeypatch, let_go)
    try:
        assert S.quiet_read(ctx, lambda: "read") == "read"
        assert clock.sleeps == 1
    finally:
        free.set()
        t.join()


def test_past_the_bound_a_moved_network_is_read_twice_only(monkeypatch):
    ctx = _ctx()
    clock = _clock(monkeypatch)
    calls = []

    def read():
        calls.append(1)
        clock.now += 5
        ctx.write_epoch.value += 2

    with pytest.raises(S.NetworkBusy):
        S.quiet_read(ctx, read)
    assert len(calls) == 2


@pytest.mark.parametrize("when", ["during the wait", "during the read"])
def test_a_context_published_in_its_place_is_never_answered_from(monkeypatch, when):
    """``set_network`` and undo publish a new context with the same lock and
    epoch: the old one must not be read."""
    from services.pypsa_service import PyPSAService

    old, new = _ctx(), _ctx()
    old.registry_key = "org:p"
    published = {"org:p": old}
    monkeypatch.setattr(
        PyPSAService, "get_context", classmethod(lambda cls, k: published.get(k))
    )

    def replace(*_):
        published["org:p"] = new
        if old.mutation_lock.locked():
            old.mutation_lock.release()

    _clock(monkeypatch, replace)
    if when == "during the wait":
        old.mutation_lock.acquire()
    read = (lambda: replace()) if when == "during the read" else (lambda: "old")
    with pytest.raises(S.NetworkBusy):
        S.quiet_read(old, read)


def test_an_error_from_a_replaced_context_is_busy_not_its_own(monkeypatch):
    from services.pypsa_service import PyPSAService

    old = _ctx()
    old.registry_key = "org:p"
    published = {"org:p": old}
    monkeypatch.setattr(
        PyPSAService, "get_context", classmethod(lambda cls, k: published.get(k))
    )
    _clock(monkeypatch)

    def read():
        published["org:p"] = _ctx()
        raise ValueError("half changed")

    with pytest.raises(S.NetworkBusy):
        S.quiet_read(old, read)


def test_a_replacement_counted_during_the_read_is_busy(monkeypatch):
    """No registry slot names the context: the shared count alone sees it."""
    ctx = _ctx()
    ctx.write_epoch.replacements = 0
    _clock(monkeypatch)

    def read():
        ctx.write_epoch.replacements += 1
        return "old network"

    with pytest.raises(S.NetworkBusy):
        S.quiet_read(ctx, read)


@pytest.mark.parametrize("replaced", [False, True])
def test_only_the_published_context_is_read_at_all(monkeypatch, replaced):
    from services.pypsa_service import PyPSAService

    ctx = _ctx()
    ctx.registry_key = "org:p"
    slot = _ctx() if replaced else ctx
    monkeypatch.setattr(PyPSAService, "get_context", classmethod(lambda cls, k: slot))
    _clock(monkeypatch)
    calls = []

    def read():
        calls.append(1)
        return "read"

    if replaced:
        with pytest.raises(S.NetworkBusy):
            S.quiet_read(ctx, read)
    else:
        assert S.quiet_read(ctx, read) == "read"
    assert len(calls) == (0 if replaced else 1)
