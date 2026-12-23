"""An ordered map over worker processes, for the island checks' independent
runs (the frequency study's hours, the cuts' failing events).

``ordered_map`` returns what a plain loop would, in the input order, so a
table built from it is row for row the serial one; it runs serially at one
worker. The workers are spawned (never forked: the backend calls this from
a thread), build the shared context once each with ``init(*initargs)`` and
return ``fn(context, item)`` per item; serially the context is built once in
the caller, so nothing is kept between maps. A worker's exception is raised
here with its traceback (the pool attaches it as the cause), the first
failing item in input order, as the serial loop would; a worker that dies
ends the map (``BrokenProcessPool``, naming the first item without a result:
every open item is lost with it, so that one need not be the cause). ``should_stop()`` is asked between
items and, once True, the pending items are cancelled, the running workers
are terminated and ``Stopped`` is raised, with no worker left behind.

A caller that spawns re-imports its ``__main__`` in every worker, so a
script that calls this without an ``if __name__ == "__main__"`` guard fails;
gridspine's own callers therefore default to one worker, and the campus
service asks for ``workers()`` explicitly.
"""
import atexit
import functools
import logging
import multiprocessing
import os
import pickle
import sys
from concurrent.futures import FIRST_EXCEPTION, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool

logger = logging.getLogger(__name__)

#: The environment variable that sets the worker count (1: serial).
WORKERS_ENV = "GRIDSPINE_WORKERS"
#: The default ceiling: the campus run shares the machine with the solve
#: queue and the backend.
MAX_DEFAULT_WORKERS = 4
#: How often a parallel map asks ``should_stop``, s.
POLL_S = 0.5


_CONTEXT = None          # a worker process's context (``_start``); never set in the caller


def _start(init, initargs):
    global _CONTEXT
    _CONTEXT = init(*initargs)


def _call(fn, item):
    return fn(_CONTEXT, item)


class Stopped(Exception):
    """``should_stop()`` was True: the map ended before its last item."""


def workers() -> int:
    """The worker count for the campus service: 1 in a frozen (packaged)
    app, whatever ``GRIDSPINE_WORKERS`` says (spawning from the frozen
    binary is untested); else ``GRIDSPINE_WORKERS`` when it is a whole
    number (any other value is warned about and runs serially); else one
    less than the CPUs this process may use, at most
    ``MAX_DEFAULT_WORKERS``."""
    if getattr(sys, "frozen", False):
        return 1
    env = os.environ.get(WORKERS_ENV, "").strip()
    if env:
        try:
            return max(1, int(env))
        except ValueError:
            logger.warning("%s=%r is not a whole number; the island checks run serially", WORKERS_ENV, env)
            return 1
    cpus = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else (os.cpu_count() or 1)
    return max(1, min(cpus - 1, MAX_DEFAULT_WORKERS))


def _named(item) -> str:
    """An item in words: an ``(period, hour)`` as the hour it is."""
    if isinstance(item, tuple) and len(item) == 2 and all(isinstance(x, int) for x in item):
        return f"period {item[0]} hour {item[1]}"
    return f"item {item!r:.80}"


def used(n_workers, n_items) -> int:
    """The processes ``ordered_map`` runs ``n_items`` on at ``n_workers``:
    never more than the items, and 1 (the caller's own) when serial."""
    return max(1, min(max(1, int(n_workers)), n_items))


def ordered_map(fn, items, init, initargs=(), *, n_workers=1, should_stop=None, progress=None) -> list:
    """``[fn(init(*initargs), item) for item in items]``, the context built
    once per process, over ``used(n_workers, len(items))`` processes.
    ``fn`` and ``init`` must be module-level functions, and the arguments
    and results picklable. ``progress(done, len(items))`` is told, in the
    caller, as items finish."""
    items = list(items)
    n = used(n_workers, len(items))
    if n <= 1:
        context, out = init(*initargs), []
        for item in items:
            if should_stop is not None and should_stop():
                raise Stopped
            out.append(fn(context, item))
            if progress is not None:
                progress(len(out), len(items))
        return out
    pool = ProcessPoolExecutor(n, mp_context=multiprocessing.get_context("spawn"), initializer=_start,
                               initargs=(init, initargs))
    done_ok = False
    try:
        futures = [pool.submit(_call, fn, item) for item in items]
        pending = set(futures)
        while pending:
            if should_stop is not None and should_stop():
                raise Stopped
            finished, pending = wait(pending, timeout=POLL_S, return_when=FIRST_EXCEPTION)
            failed = [i for i, f in enumerate(futures) if f in finished and f.exception() is not None]
            if failed:
                # the serial loop would raise the first failing item: let the
                # items before this one finish, then raise the first failure
                for f in futures[failed[0] + 1:]:
                    f.cancel()
                wait(futures[:failed[0]])
                at, error = next((i, f.exception()) for i, f in enumerate(futures) if f.exception() is not None)
                if isinstance(error, BrokenProcessPool):
                    raise BrokenProcessPool("a worker process died, for want of memory perhaps; "
                                            f"{_named(items[at])} is the first without a result") from error
                raise error
            if progress is not None and finished:
                progress(len(items) - len(pending), len(items))
        out = [f.result() for f in futures]
        done_ok = True
        return out
    finally:
        if not done_ok:
            # cancel what has not started, end what has, then reap them all
            # (Python 3.14 has ProcessPoolExecutor.terminate_workers for this)
            for p in list((getattr(pool, "_processes", None) or {}).values()):
                p.terminate()
        pool.shutdown(wait=True, cancel_futures=True)


#: How long a stopped or abandoned process may take to end by itself, s.
END_S = 10.0


def _tell(conn, name, *args):
    conn.send((name, args))


def _apart(conn, stop, fn, args, kw, tells):
    """The body of ``run_apart``'s process."""
    parent = multiprocessing.parent_process()
    kw.update({name: functools.partial(_tell, conn, name) for name in tells})
    kw["should_stop"] = lambda: stop.is_set() or not parent.is_alive()
    try:
        word, what = "done", fn(*args, **kw)
    except Exception as exc:                                    # noqa: BLE001 - raised again in the caller
        word, what = "error", exc
    try:
        pickle.loads(pickle.dumps(what))
    except Exception:                                           # noqa: BLE001 - an exception that does not travel
        word, what = "error", RuntimeError(f"{type(what).__name__}: {what}")
    conn.send((word, what))


def run_apart(fn, *args, should_stop, tells=None, **kw):
    """``fn(*args, **kw)`` in a process of its own, so that a long
    calculation leaves the caller's Python free for its other threads. ``fn``
    is a module-level function that takes ``should_stop`` and the callbacks
    named in ``tells`` (``{name: callback}``); these are called here, and
    ``should_stop`` is asked here every ``POLL_S``. Its exception is raised
    here; one that dies without a word raises ``BrokenProcessPool``. It may
    start workers itself (``ordered_map``) and ends when the caller's process
    does. In a frozen app it runs in the caller, as ``workers`` does."""
    tells = tells or {}
    if getattr(sys, "frozen", False):
        return fn(*args, should_stop=should_stop, **tells, **kw)
    ctx = multiprocessing.get_context("spawn")
    here, there = ctx.Pipe(duplex=False)
    stop = ctx.Event()
    # never a daemon: a daemonic process may not start workers
    process = ctx.Process(target=_apart, args=(there, stop, fn, args, kw, tuple(tells)), daemon=False)

    def end():
        stop.set()
        process.join(END_S)
        if process.is_alive():
            process.kill()
            process.join()

    process.start()
    there.close()
    atexit.register(end)             # before multiprocessing waits for it, however long it runs
    try:
        while True:
            if not stop.is_set() and should_stop():
                stop.set()
            if not here.poll(POLL_S):
                continue
            try:
                word, what = here.recv()
            except EOFError:
                process.join()
                raise BrokenProcessPool("its process ended without a result, for want of memory perhaps "
                                        f"(exit code {process.exitcode})") from None
            if word == "done":
                return what
            if word == "error":
                raise what
            tells[word](*what)
    finally:
        end()
        atexit.unregister(end)
        here.close()
