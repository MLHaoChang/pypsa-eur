"""The grid study's spawned workers share the lifetime of the study."""

import errno
import multiprocessing
import os
import selectors
import socket
import threading
import time
from contextlib import ExitStack

import pytest

from gridspine.static import parallel


def _cleanup_on_disconnect(connection):
    # The test can always release its own workers, including on a failed check.
    # This socket belongs to pytest, so killing the study cannot close it.
    try:
        connection.recv(1)
    finally:
        os._exit(2)


def _report_pid(connection):
    connection.sendall(f"{os.getpid()}\n".encode("ascii"))


def _init_worker(address, barrier, phase):
    connection = socket.create_connection(address, timeout=15)
    connection.settimeout(None)
    threading.Thread(
        target=_cleanup_on_disconnect, args=(connection,), daemon=True
    ).start()
    if phase == "initializing":
        _report_pid(connection)
        threading.Event().wait(60)
    return connection, barrier, phase


def _study_item(context, item):
    connection, barrier, phase = context
    barrier.wait(timeout=15)  # both workers must take a job
    _report_pid(connection)
    if phase == "computing":
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            item += sum(i * i for i in range(1000))
            time.sleep(0.01)  # keep the deliberate long job cheap for CI
    return item


def _study(address, phase, barrier, completed):
    def keep_pool_open(done, total):
        if done == total:
            completed.send_bytes(b"done")
            threading.Event().wait(60)  # both helpers are now waiting for work

    parallel.ordered_map(
        _study_item,
        range(2),
        _init_worker,
        (address, barrier, phase),
        n_workers=2,
        progress=keep_pool_open,
    )


@pytest.mark.parametrize("phase", ["waiting", "computing", "initializing"])
def test_both_spawned_helpers_end_when_the_study_is_killed(phase):
    ctx = multiprocessing.get_context("spawn")
    with ExitStack() as resources, socket.create_server(("127.0.0.1", 0)) as listener:
        exits = resources.enter_context(selectors.DefaultSelector())
        startup_deadline = time.monotonic() + 15
        received, completed = ctx.Pipe(duplex=False)
        barrier = ctx.Barrier(2)
        with received, completed:
            study = ctx.Process(
                target=_study, args=(listener.getsockname(), phase, barrier, completed)
            )
            study.start()
            completed.close()
            try:
                workers = {}
                for _ in range(2):
                    listener.settimeout(max(0, startup_deadline - time.monotonic()))
                    connection, _ = listener.accept()
                    resources.enter_context(connection)
                    connection.settimeout(max(0, startup_deadline - time.monotonic()))
                    with connection.makefile("rb") as worker:
                        pid = int(worker.readline())
                    # A Linux pidfd confirms exit even if the orphan is not reaped.
                    # Elsewhere the socket stays open for the worker's lifetime.
                    handle = connection
                    if hasattr(os, "pidfd_open"):
                        try:
                            handle = os.pidfd_open(pid)
                        except OSError as error:
                            if error.errno not in (
                                errno.ENOSYS,
                                errno.EPERM,
                                errno.EACCES,
                            ):
                                raise
                        else:
                            resources.callback(os.close, handle)
                    workers[handle] = pid
                    exits.register(handle, selectors.EVENT_READ)
                assert (
                    len(set(workers.values())) == 2
                    and study.pid not in workers.values()
                ), workers
                if phase == "waiting":
                    assert received.poll(max(0, startup_deadline - time.monotonic())), (
                        workers
                    )
                    assert received.recv_bytes() == b"done"

                assert study.is_alive(), f"study exited before kill: {study.exitcode}"
                assert not exits.select(timeout=0), (
                    f"{phase} workers exited before the kill: {workers}"
                )
                deadline = time.monotonic() + 30
                study.kill()
                while workers:
                    closed = exits.select(timeout=max(0, deadline - time.monotonic()))
                    assert closed, (
                        f"{phase} workers still alive after 30 s: {list(workers.values())}"
                    )
                    for key, _ in closed:
                        handle = key.fileobj
                        if isinstance(handle, socket.socket):
                            assert handle.recv(1) == b"", workers[handle]
                        exits.unregister(handle)
                        del workers[handle]
            finally:
                if study.is_alive():
                    study.kill()
                study.join(timeout=5)
                study.close()


def test_start_without_a_parent_stays_in_this_process_without_a_thread(monkeypatch):
    assert multiprocessing.parent_process() is None
    monkeypatch.setattr(parallel, "_CONTEXT", None)

    def unexpected_thread(*args, **kwargs):
        pytest.fail("_start created a thread without a multiprocessing parent")

    monkeypatch.setattr(threading, "Thread", unexpected_thread)
    parallel._start(int, (42,))
    assert parallel._CONTEXT == 42


def _add(base, item):
    return base + item


def test_repeated_maps_equal_the_serial_results():
    for base, items in [(10, [3, 1, 2]), (20, [2, 3, 1])]:
        serial = parallel.ordered_map(_add, items, int, (base,), n_workers=1)
        assert serial == [base + item for item in items]
        assert parallel.ordered_map(_add, items, int, (base,), n_workers=2) == serial
    assert parallel.ordered_map(_add, [0, 1], os.getpid, n_workers=1) == [
        os.getpid(),
        os.getpid() + 1,
    ]
    assert parallel.ordered_map(_add, [0], os.getpid, n_workers=2) == [os.getpid()]
