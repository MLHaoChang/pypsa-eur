"""
The solver bridge: while one `run_simulation` / `run_ac_pf_stage` tool call
runs, `solver_log_bridge` subscribes to the active solver's BufferedLogQueue
and yields a `tool_progress` payload per log line, tagged by
`_classify_solver_line` (PHASE / VALIDATION / TRACEBACK / ERROR / INFO) so the
panel can style it. The F9 / F10 / M3 invariants it keeps are in its docstring.

Moved from harness/loop.py (the former services/chat_service.py), chat
harness issue 08, by AST selection of whole top-level nodes; the loop
re-imports every function and class, so `chat_service.<name>` is the same
object, and forwards every tunable (PEP 562). A tunable or a patched
function that lives here is patched on THIS module (harness/README.md,
"Splitting the loop").
"""
from __future__ import annotations

from collections.abc import Callable, Generator
from typing import Any
import logging
import time

from harness.session import ChatSession
from services.project_context import ProjectContext
from services.stream_access import DRAFT

logger = logging.getLogger(__name__)

_TERMINAL_POLL_S = 0.5
_TERMINAL = ("completed", "failed", "aborted", "idle")


def _call(hook: Callable[[], None] | None, name: str) -> None:
    if hook is None:
        return
    try:
        hook()
    except Exception:  # noqa: BLE001 — a completion hook must not break the monitor
        logger.exception("detached solver %s hook failed", name)


def _classify_solver_line(line: str) -> str:
    """
    Tag a solver log line for the chat `tool_progress` frame so the UI can
    style PHASE / VALIDATION / TRACEBACK distinctly (mirrors
    routers/simulation.py [PHASE] / [VALIDATION] / TRACEBACK markers).
    """
    if line.startswith("[PHASE]"):
        return "PHASE"
    if line.startswith("[VALIDATION]"):
        return "VALIDATION"
    if line.startswith("TRACEBACK"):
        return "TRACEBACK"
    if line.startswith("ERROR"):
        return "ERROR"
    return "INFO"


DETACHED_PROGRESS_MAXLEN: int = 200


def start_detached_solver_monitor(
    session: ChatSession,
    ctx: ProjectContext,
    *,
    tool_use_id: str,
    tool_name: str,
    poll_interval: float = 0.1,
    on_terminal: Callable[[], None] | None = None,
    on_superseded: Callable[[], None] | None = None,
    is_pending: Callable[[], bool] | None = None,
    monitor_generation: int | None = None,
    job_id: str | None = None,
) -> None:
    """Run ``solver_log_bridge`` on a daemon thread after turn handoff (issue 11).

    Progress is buffered on the session (same payload keys as ``tool_progress``)
    so the turn can return immediately. Callers drain via
    ``session.drain_detached_progress()``.

    ``on_terminal`` runs once on the monitor thread when THIS solve is terminal,
    also when a session abort ended the bridge first. The solve is the one whose
    log queue and thread the solver state held at monitor start; when another
    solve has replaced them before this one was seen terminal, ``on_superseded``
    runs instead, since the state then holds the other solve's outcome. Waiting
    after the bridge stops once ``is_pending`` returns False.
    """
    import threading

    def _project() -> str:
        """Whose log it is: GET /progress checks it and leaves it out."""
        return str(ctx.project_uuid) if ctx.project_uuid else DRAFT

    def _identity(state: dict) -> tuple:
        return (state.get("log_queue"), state.get("thread"))

    with ctx.solver_state_lock:
        solve = _identity(ctx.solver_state)

    def _state() -> tuple[str | None, bool]:
        """(status, still this solve's state)."""
        with ctx.solver_state_lock:
            return ctx.solver_state.get("status"), _identity(ctx.solver_state) == solve

    def _done() -> bool:
        status, same = _state()
        return status in _TERMINAL or not same

    def _note_end() -> None:
        """live-voice 11c: a `job_terminal` item once this solve has ended.

        Called once: `_settle` notes the end exactly when it settles; the
        no-`on_terminal` path notes it in its `finally` when the solve has
        ended, or else once its wait after a turn abort sees the end. The
        item names the job only; the progress route re-reads the job's view
        for whoever is reading the stream, so a replay is ACL-checked too.
        """
        if job_id is None:
            return
        session.append_detached_progress({
            "frame": "job_terminal",
            "project_uuid": _project(),
            "job_id": job_id,
            "tool_use_id": tool_use_id,
        })

    def _settle() -> bool:
        """Publish once this solve's outcome is known; True when settled."""
        status, same = _state()
        if not same:
            _call(on_superseded, "on_superseded")
            _note_end()
            return True
        if status in _TERMINAL:
            _call(on_terminal, "on_terminal")
            _note_end()
            return True
        return False

    # live-voice 11b: the generation is the caller's (one read shared with any
    # in-turn hold) or read here, on the caller's thread, so a Stop monitoring
    # sent before the thread starts still ends this watch.
    generation = monitor_generation
    if generation is None:
        generation_of = getattr(session, "monitor_generation", None)
        generation = generation_of() if generation_of is not None else None

    def _run() -> None:
        session.mark_detached_monitor(tool_use_id, tool_name, active=True)
        settled = on_terminal is None
        try:
            for prog in solver_log_bridge(
                session, ctx,
                poll_interval=poll_interval,
                is_solver_done=_done,
                monitor_generation=generation,
            ):
                session.append_detached_progress({
                    "tool_use_id": tool_use_id,
                    "tool_name": tool_name,
                    "project_uuid": _project(),
                    **prog,
                })
        finally:
            if not settled:
                settled = _settle()
            elif _done():
                _note_end()
            session.mark_detached_monitor(tool_use_id, tool_name, active=False)
        # A session abort ends the bridge, not the solve: wait it out so the
        # run is still published once (a process exit is read as interrupted).
        while not settled:
            if is_pending is not None and not is_pending():
                logger.debug("detached solver %s: run no longer pending", tool_use_id)
                return
            time.sleep(_TERMINAL_POLL_S)
            settled = _settle()
        # live-voice 11c: the plan step's monitor (no on_terminal) also waits
        # out a turn abort so its solve's end is still logged once, as the
        # path above does (after which the solve is done, so this is skipped);
        # Stop monitoring ends the watch for good.
        if job_id is not None and not _done():
            while not _stopped():
                if _done():
                    _note_end()
                    return
                time.sleep(_TERMINAL_POLL_S)

    def _stopped() -> bool:
        # `generation` is None only for a session without the method (11b).
        return generation is not None and session.monitor_generation() != generation

    threading.Thread(
        target=_run,
        name=f"detached-solver-{tool_use_id[:8]}",
        daemon=True,
    ).start()


def solver_log_bridge(
    session: ChatSession,
    ctx: ProjectContext,
    *,
    poll_interval: float = 0.05,
    is_solver_done: Callable[[], bool] | None = None,
    monitor_generation: int | None = None,
) -> Generator[dict[str, Any], None, None]:
    """
    Subscribe to the ACTIVE solver's BufferedLogQueue for the lifetime of one
    `run_simulation` / `run_ac_pf_stage` tool call, yielding `tool_progress`
    payloads dict[{"line": str, "kind": str}] for each new log line.

    F10 invariant — capture `(ctx, log_queue)` ONCE under
    `ctx.solver_state_lock`. If the user switches active project mid-tool,
    the captured queue STILL belongs to the original ctx (the one that
    actually started the solve), so the chat agent observes a consistent
    stream and a quiet end-of-stream when that solver finishes.

    F9 invariant — `try / finally` unsubscribe so a closed browser tab can
    never leak the per-subscriber deque + lock.

    M3 / F8 — the None sentinel is NEVER appended to the subscriber deque
    (Phase 0 BufferedLogQueue.put: the fanout sits INSIDE the
    `if item is not None:` block). The bridge therefore never sees None and
    keeps polling until `is_solver_done()` returns True OR the session
    abort_event fires OR the session stops monitoring (live-voice 11b: its
    monitor generation moves past `monitor_generation`, read at the first poll when
    not given). Stopping ends the observation only, never the solve.
    """
    # F10: snapshot under solver_state_lock so a concurrent project switch
    # cannot swap the queue out from under us.
    with ctx.solver_state_lock:
        log_queue = ctx.solver_state.get("log_queue")
    if log_queue is None:
        return  # no active solver to bridge

    generation_of = getattr(session, "monitor_generation", None)
    if monitor_generation is None and generation_of is not None:
        monitor_generation = generation_of()
    sub_id, dq = log_queue.subscribe()
    try:
        while True:
            if session.abort_event.is_set():
                return
            if generation_of is not None and generation_of() != monitor_generation:
                return
            drained = 0
            while dq:
                line = dq.popleft()
                yield {"line": line, "kind": _classify_solver_line(line)}
                drained += 1
                if drained >= 64:
                    break  # don't starve the abort check on a burst
            if is_solver_done is not None and is_solver_done():
                # Drain any final tail (the solver's last few lines may have
                # landed AFTER our last poll but BEFORE the done flag flipped).
                while dq:
                    line = dq.popleft()
                    yield {"line": line, "kind": _classify_solver_line(line)}
                return
            time.sleep(poll_interval)
    finally:
        # F9: unsubscribe always — closed SSE, abort, exception, normal end.
        log_queue.unsubscribe(sub_id)
