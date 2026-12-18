"""The backup/restore gate around a chat row write (AA 39 (b), AA39-ROLLBACK-1).

A row write (`outcomes.ROW_WRITE_TOOLS`) may change only the paths its
arguments name. The gate runs on the tool worker, around the handler, so the
thread that holds the project's `mutation_lock` is the one that writes:

1. resolve the note's context once, take its `mutation_lock`, and refuse if
   the active context is no longer that one (the handler would write another
   project);
2. `write_epoch.begin()`, then, inside one `try`: measure the network, back it
   up in memory (below `MAX_BACKUP_CELLS`), map the state, run the handler,
   map the state again and diff it with `outcomes.extra_paths`;
3. restore the backup when the handler raised or the diff holds a path the
   call did not name. Then the verdict reads `denied` / `extra_edits`;
4. `finally`: `write_epoch.end()` and release the lock, however it ended.

Above the cap nothing is backed up: the write runs as before the gate and an
extra edit reads `partial` with `reason: "unstaged_size_cap"`.

The restore is in place: every component's static frame and series, the
network's own attributes (`n.meta`, the snapshots and weightings, the custom
`_ic_link_limits` / `_objective` / ... attributes), the user series and their
provenance, the transient rows and the dirty flag. `id(n)`, the components'
back-references and a live `_model` stay as they are. The edit counter and the
input generation stay bumped (cache invalidation only). The turn's undo step
is dropped only when this call pushed it, by identity (`undo_service.discard`),
and kept when a later call of the turn skipped its own push for it (AA 49:
the step restores the state before that call too). Over the cap nothing rolls
back, so such a kept step also reverts this call's unstaged write when the
user undoes the later call.

A delete's disk half (its site footprint and 3D placement,
`network_crud.purge_component_side_data`) is deferred to the commit through
`defer_disk`, so a rollback leaves the disk untouched. The change log's entry
waits for the commit the same way (`defer_log`, AA 49), so a rolled-back call
leaves no "Deleted X" behind. Both share one queue, run at the commit in call
order, each step guarded: a step that raises is logged and never fails the
commit or skips the steps after it. Known gap: an entry logged off the gate's
thread is written at once (the audit log never refuses a write), so it stays
even when the gated write later rolls back. No row-write handler hops threads
today; the tool worker that runs the gate copies the turn's context.

For the handler's run the gate pins the active context to its own (a fresh
turn cell on its thread), so every `get_network()` in the handler resolves to
the context it locked and backed up, even if another thread of the turn
switches projects meanwhile. Just before the commit, after the diff is read,
it re-checks the active context: a switch during the handler or the read-back
rolls the write back and refuses (`project_switched_mid_write`), as a switch
before the gate does (AA 49). Either refusal reads `failed` with that reason.
Over the cap the write stands in the noted project; its read-back judges that
project and names it.

A checked turn's `update_component` goes through this gate too (AA 49 item 1):
its effect contract names one row's attributes, yet `harness.effects.execute`
only compares the input fingerprint afterwards, which misses an edit outside
the model inputs (`n.meta`) and restores nothing. The loop wraps the handler
here with `effects.note_for_gate` (the row-write note of the same cells) and
`execute` reads the verdict: a rolled-back call records `failed`
(`rolled_back_extra_edits`) and is refused with the network as it was. That
note is `strict`: a diff the gate cannot read rolls back too, where an
ordinary turn's write would stand. `execute` refuses before the handler when
the call has no gate note for its context. Over the cap the checked write runs
unstaged, as before the gate, and only the input fingerprint judges it: an
extra input edit reads `uncertain` and stays, and an extra non-input edit is
not seen. Refusing there would stop checked edits on large networks that work
today (about 1,700 full-year series columns reach the cap).

What the diff sees (`outcomes.state_map`): the snapshots and both weightings,
`n.meta`, every component's static cells (so a new or dropped row, carriers
included) and series, and the user series. It does not see the network's other
attributes (`n.name`, the custom `_ic_link_limits` / `_objective` / ...
attributes) or context fields beyond the network: an extra edit only there is
not refused. The restore still puts them back when the call rolls back for
another reason.
"""

from __future__ import annotations

import contextvars
import copy
import functools
import logging
from typing import Any

from fastapi import HTTPException

# About 8 bytes and 4.4 ns per cell: 1.5e7 cells is ~120 MB for the backup,
# 25% of the undo budget (`undo_service.MAX_BYTES`, pinned by a test).
MAX_BACKUP_CELLS = 15_000_000
BYTES_PER_CELL = 8
UNDO_BUDGET_SHARE = 0.25

SWITCHED_MESSAGE = (
    "The open project changed before this edit ran, so nothing was changed. "
    "Ask again in the project you mean."
)

# Network attributes that are not data: never copied, never restored.
_NOT_DATA = frozenset(
    {"_components", "_model", "optimize", "cluster", "statistics", "plot"}
)


log = logging.getLogger(__name__)

# The disk effects a staged write defers to its commit (a delete's footprint
# purge); None outside a staged write, where they run at once.
_DEFERRED_DISK: contextvars.ContextVar[list | None] = contextvars.ContextVar(
    "write_gate_deferred_disk", default=None
)


def defer_disk(fn, *args) -> bool:
    """Queue `fn(*args)` for the staged write's commit. False when no staged
    write runs on this context: the caller runs it now."""
    queued = _DEFERRED_DISK.get()
    if queued is None:
        _refuse_a_thread_hop()
        return False
    queued.append((fn, args))
    return True


def defer_log(append) -> bool:
    """Queue a change-log `append()` for the staged write's commit (AA 49).
    False when no staged write runs on this context: the caller appends now.
    Unlike `defer_disk` a thread hop is not refused: the audit log must never
    break a mutation, so off the gate's thread the entry is written at once."""
    queued = _DEFERRED_DISK.get()
    if queued is None:
        return False
    queued.append((append, ()))
    return True


def _pinned(ctx):
    """Pin the active context to `ctx` on this thread (AA 49 item 3): a fresh
    turn cell, so a switch another thread makes to the shared cell is not
    seen by the handler. Returns the token for `_unpin`."""
    from services.pypsa_service import PyPSAService

    return PyPSAService._turn_cell.set([ctx])


def _unpin(token) -> None:
    from services.pypsa_service import PyPSAService

    PyPSAService._turn_cell.reset(token)


def _refuse_a_thread_hop() -> None:
    """No queue here, yet a gated write is in flight on another thread: the
    disk step left the gate's thread (the ContextVar does not cross it), and
    running it now would land before the verdict. Refuse instead."""
    from services.pypsa_service import PyPSAService

    try:
        epoch = PyPSAService.get_active_context().write_epoch
    except Exception:  # noqa: BLE001 - no project, no gate
        return
    if epoch.held_elsewhere():
        raise RuntimeError("write gate: a deferred disk step ran off the gate's thread")


def _run_deferred(queued: list) -> None:
    """After the commit, still under the lock. A raise orphans a footprint
    (the row is gone, its record stays): logged, and the commit stands."""
    for fn, args in queued:
        try:
            fn(*args)
        except Exception:  # noqa: BLE001 - the network write is committed
            log.exception("write gate: a deferred disk step failed for %r", args)


class ProjectSwitched(HTTPException):
    """The active project changed between the note and the gate: nothing ran."""

    def __init__(self) -> None:
        super().__init__(
            409,
            {"error_kind": "project_switched_mid_turn", "message": SWITCHED_MESSAGE},
        )


def cells(n, user_ts: dict | None = None) -> int:
    """Static cells, series cells and user-series points: what a backup copies."""
    total = 0
    for c in n.components.values():
        total += int(c.static.size)
        total += sum(int(df.size) for df in c.dynamic.values())
    for series in (user_ts or {}).values():
        total += int(getattr(series, "size", 0) or 0)
    return total


def _copy_value(value):
    copier = getattr(value, "copy", None)
    if hasattr(value, "index") and callable(copier):  # a pandas object
        return copier(deep=True)
    return copy.deepcopy(value)


def backup(ctx) -> dict:
    """Everything a row write can change on `ctx`, copied (the caller holds
    the lock; see the module note for what is left out)."""
    n = ctx.network
    return {
        "network": n,
        "components": {
            c.name: (
                c.static.copy(deep=True),
                {attr: df.copy(deep=True) for attr, df in c.dynamic.items()},
            )
            for c in n.components.values()
        },
        "attrs": {
            key: copy.deepcopy(value)
            for key, value in vars(n).items()
            if key not in _NOT_DATA
        },
        "model": getattr(n, "_model", None),
        "user_ts": {k: _copy_value(v) for k, v in ctx.user_ts.items()},
        "user_ts_meta": copy.deepcopy(ctx.user_ts_meta),
        "user_ts_unreadable": copy.deepcopy(getattr(ctx, "user_ts_unreadable", None)),
        "transient_rows": copy.deepcopy(ctx.transient_rows),
    }


def restore(ctx, saved: dict) -> None:
    """Put `saved` back into the same objects (the caller holds the lock)."""
    n = saved["network"]
    if ctx.network is not n:
        ctx.network = n  # a handler swapped it: the old object comes back
    for c in n.components.values():
        static, dynamic = saved["components"][c.name]
        c.static = static
        c.dynamic = type(c.dynamic)(dynamic)
    for key in [k for k in vars(n) if k not in _NOT_DATA and k not in saved["attrs"]]:
        delattr(n, key)
    for key, value in saved["attrs"].items():
        setattr(n, key, value)
    n._model = saved["model"]
    ctx.user_ts.clear()
    ctx.user_ts.update(saved["user_ts"])
    ctx.user_ts_meta.clear()
    ctx.user_ts_meta.update(saved["user_ts_meta"])
    if hasattr(ctx, "user_ts_unreadable"):
        ctx.user_ts_unreadable = saved["user_ts_unreadable"]
    ctx.transient_rows = saved["transient_rows"]
    from services.pypsa_service import PyPSAService

    PyPSAService._clear_swap_caches()  # the id(n)-keyed rep-period cache


def _drop_undo_step(ctx, session, token) -> None:
    """This call's own undo step, by identity; an earlier write's step stays."""
    if token is None:
        return
    from services import undo_service

    if session is None:
        undo_service.discard(token, ctx.undo)
        return
    stack = ctx.undo
    # Under the session's undo lock, so the dispatch thread's check-and-mark
    # (`loop._snapshot_for_turn_undo`) sees either the step or its absence
    # (AA 49 item 5). A later call that skipped its push for this step keeps
    # it: the step still restores the state before that call.
    with session._undo_lock:
        if any(stack is r for r in session._undo_relied):
            return
        if undo_service.discard(token, stack):
            session._undo_snapshotted[:] = [
                done for done in session._undo_snapshotted if done is not stack
            ]


def wrap(handler, note: dict, *, session=None, undo_token=None, dirty_before=None):
    """`handler` behind the gate. The verdict goes on `note["gate"]`, which
    `outcomes.classify_write` reads (the return path and the late read alike)."""

    @functools.wraps(handler)
    def gated(*args, **kwargs):
        return run(handler, note, args, kwargs, session, undo_token, dirty_before)

    return gated


def run(handler, note, args, kwargs, session, undo_token, dirty_before):
    from harness import outcomes
    from services.pypsa_service import PyPSAService

    ctx = note["ctx"]  # resolved once, at the note (condition 1)
    gate: dict[str, Any] = {"staged": False, "rolled_back": False}
    note["gate"] = gate
    with ctx.mutation_lock:
        if PyPSAService.get_active_context() is not ctx:
            gate["refused"] = "project_switched_mid_turn"
            _undo_seams(ctx, note, session, undo_token, dirty_before)
            raise ProjectSwitched()
        epoch = ctx.write_epoch
        epoch.begin()
        try:
            from services.user_timeseries import _user_ts_lock

            try:
                with _user_ts_lock:
                    size = cells(ctx.network, ctx.user_ts)
                    gate["cells"] = size
                    saved = backup(ctx) if size <= MAX_BACKUP_CELLS else None
                    before = outcomes._live_state(ctx) if saved is not None else None
            except BaseException:
                # Nothing ran: the seams the loop crossed before the gate go back.
                _undo_seams(ctx, note, session, undo_token, dirty_before)
                raise
            gate["staged"] = saved is not None
            if saved is None:
                pin = _pinned(ctx)
                try:
                    return handler(*args, **kwargs)
                finally:
                    _unpin(pin)
            queued: list = []
            token = _DEFERRED_DISK.set(queued)
            pin = _pinned(ctx)
            try:
                result = handler(*args, **kwargs)
            except BaseException:
                _roll_back(ctx, saved, note, session, undo_token, dirty_before)
                gate["rolled_back_on_raise"] = True
                raise
            finally:
                _unpin(pin)
                _DEFERRED_DISK.reset(token)
            try:
                extra = outcomes.extra_paths(note, before, outcomes.read_write(note))
            except BaseException:
                _roll_back(ctx, saved, note, session, undo_token, dirty_before)
                gate["rolled_back_on_raise"] = True
                raise
            if isinstance(extra, list) and extra:
                _roll_back(ctx, saved, note, session, undo_token, dirty_before)
                gate.update(rolled_back=True, paths_extra=extra)
                return result
            if not isinstance(extra, list) and note.get("strict"):
                # A checked turn's write must be judged (AA 49 item 1): a diff
                # that cannot be read goes back as an extra edit would.
                _roll_back(ctx, saved, note, session, undo_token, dirty_before)
                gate.update(rolled_back=True, unreadable=True)
                return result
            if PyPSAService.get_active_context() is not ctx:
                # Switched during the handler or the read-back, checked last
                # before the commit: the writes landed on `ctx` (the pin), and
                # they go back, with the queued log and disk steps.
                _roll_back(ctx, saved, note, session, undo_token, dirty_before)
                gate["refused"] = "project_switched_mid_write"
                raise ProjectSwitched()
            _run_deferred(queued)  # committed: the disk half now
            return result
        finally:
            epoch.end()


def _roll_back(ctx, saved, note, session, undo_token, dirty_before) -> None:
    from services.user_timeseries import _user_ts_lock

    with _user_ts_lock:  # as the backup was taken: no reader sees a half-restore
        restore(ctx, saved)
    _undo_seams(ctx, note, session, undo_token, dirty_before)


def _undo_seams(ctx, note, session, undo_token, dirty_before) -> None:
    """The dirty mark and the undo push the loop made before the gate, for a
    call that changed nothing in the end (refused, or rolled back)."""
    from services import dirty_state

    # The dirty flag goes back only when no other edit seam was crossed since
    # this call's own (`note["revision"]` is read after its bump).
    if dirty_before is not None and dirty_state.revision(ctx) == note.get("revision"):
        ctx.results_unsaved = dirty_before
    _drop_undo_step(ctx, session, undo_token)
