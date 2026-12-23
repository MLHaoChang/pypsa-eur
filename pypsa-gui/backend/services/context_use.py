"""
Who edited an open project, who is using it, and whether it was replaced.

Preparation for Save As. Three records, all in memory of this one server
process, as the context registry is:

* ``EditRecord`` (``ctx.edits``): the users with changes since memory and disk
  last agreed. `unsaved_by` reads it. A change nobody can be named for counts
  as `UNKNOWN`, and so does a context whose record was never started.
* Notes of use: which request, turn, run or save works on a context or on a
  project key. `in_use` reads them. A note may only make an answer more
  careful: it never allows anything.
* Two marks on a context, ``retired_by`` and ``replacing_by``: the `Work` that
  replaced it, or is replacing it. A marked context takes no edit, save, solve
  or study (`refuse_replaced`).

A `Work` is one request, chat turn, MCP call or harness run. It names its user
until it ends. Worker threads start with a copy of the caller's context
variables, so a solve or a study can outlive its `Work`; what it changes after
that is `UNKNOWN`.

LOCK ORDER. `_NOTES_LOCK` and each `EditRecord.lock` are leaves: nothing slow
runs under them, no other lock is taken while one is held, and the two are never
held together. They may be taken while `PyPSAService._registry_lock` or a
context's ``mutation_lock`` is held, never the other way round.
"""

from __future__ import annotations

import contextlib
import dataclasses
import functools
import logging
import threading
import weakref
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, NamedTuple

logger = logging.getLogger(__name__)

#: Stands for "somebody who cannot be named" in `unsaved_by`.
UNKNOWN = "unknown"

MESSAGE = (
    "This project was replaced while it was open here. Reload to continue, then "
    "check your last change: it may not have been kept."
)


# ── The edit mark ─────────────────────────────────────────────────────────────


class Mark(NamedTuple):
    """What a change to a context moves. ``count`` only grows, so no mark comes back."""

    count: int
    revision: int
    inputs: int
    results_unsaved: bool
    undo_changes: int
    series: dict
    config: Any


@dataclass
class EditRecord:
    """Who changed one context since memory and disk last agreed."""

    # Account ids and `UNKNOWN`. Never part of an answer, a log line or a file.
    users: set[str] = field(default_factory=set, repr=False)
    # The state at the last recorded change. None: nothing was recorded yet.
    mark: Mark | None = None
    count: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)


def _config_of(ctx) -> Any:
    config = ctx.solver_state.get("solver_config")
    return dataclasses.asdict(config) if dataclasses.is_dataclass(config) else config


def _read(ctx) -> Mark:
    # The series objects are held, not their ids: an id is used again once its
    # object is gone.
    return Mark(
        ctx.edits.count,
        ctx.network_revision,
        ctx.input_generation,
        bool(ctx.results_unsaved),
        ctx.undo.changes,
        dict(ctx.user_ts),
        _config_of(ctx),
    )


def _same(a: Mark, b: Mark) -> bool:
    try:
        return (
            a[:5] == b[:5]
            and a.series.keys() == b.series.keys()
            and all(a.series[key] is b.series[key] for key in a.series)
            and bool(a.config == b.config)
        )
    except Exception:  # noqa: BLE001 — cannot be compared: count it as changed
        return False


def edit_mark(ctx) -> Mark:
    """The context's mark now."""
    with ctx.edits.lock:
        return _read(ctx)


def _settle(ctx, note: _Note | None) -> None:
    """Record a change that nobody announced (the caller holds the lock).

    It is the user's of ``note`` only while nobody else has worked on the
    context since that work began."""
    record = ctx.edits
    if record.mark is None or _same(record.mark, _read(ctx)):
        return
    alone = note is not None and not note.shared
    record.users.add(note.work.name() if alone else UNKNOWN)
    record.count += 1
    record.mark = _read(ctx)


@contextlib.contextmanager
def change(ctx, *, edit: bool = True):
    """Record one change made in the block, which only sets plain attributes.
    ``edit=False``: a change that is nobody's edit, such as clearing the flag
    after a save."""
    record = getattr(ctx, "edits", None)
    if record is None:  # a stand-in without a record
        yield
        return
    work = _WORK.get()
    note = _note_of(work, ctx)
    with record.lock:
        _settle(ctx, note)
        try:
            yield
        finally:
            _add(ctx, work, edit)


def _add(ctx, work: Work | None, edit: bool) -> None:
    record = ctx.edits
    record.count += 1
    if edit:
        record.users.add(work.name() if work is not None else UNKNOWN)
    # Without a mark, what came before is not known: `unsaved_by` says so.
    if record.mark is not None:
        record.mark = _read(ctx)


def undo_changed(ctx, *, edit: bool = False) -> None:
    """One undo step of ``ctx`` was pushed (``edit=True``), taken or cleared.

    Called after the step, because the undo stack has a lock of its own."""
    record = getattr(ctx, "edits", None)
    if record is None:
        return
    work = _WORK.get()
    note = _note_of(work, ctx)
    with record.lock:
        if record.mark is not None:  # this step is known; anything else is not
            record.mark = record.mark._replace(
                undo_changes=record.mark.undo_changes + 1
            )
        _settle(ctx, note)
        _add(ctx, work, edit)


def agreed(ctx, saved: Mark | None = None) -> None:
    """Memory and disk agree: nobody has unsaved changes.

    After a load without ``saved``. After a save into the context's own folder
    with the mark taken at the export: when the context has changed since then,
    the record stays as it is."""
    record = getattr(ctx, "edits", None)
    if record is None:
        return
    with record.lock:
        now = _read(ctx)
        if saved is None or _same(saved, now):
            record.users.clear()
            record.count += 1
            record.mark = _read(ctx)


def carry(prev, new) -> None:
    """Take the record of ``prev`` over to ``new``, a new context object for the
    same work. Each context then has a record of its own."""
    note = _note_of(_WORK.get(), prev)
    with prev.edits.lock:
        _settle(prev, note)
        users, started, count = (
            set(prev.edits.users),
            prev.edits.mark is not None,
            prev.edits.count,
        )
    with new.edits.lock:
        new.edits.users |= users if started else users | {UNKNOWN}
        new.edits.count = count + 1
        new.edits.mark = _read(new)


def unsaved_by(ctx) -> frozenset[str]:
    """The users with unsaved changes in ``ctx``; `UNKNOWN` stands for anyone."""
    record = getattr(ctx, "edits", None)
    if record is None:
        return frozenset({UNKNOWN})
    with record.lock:
        users = set(record.users)
        if record.mark is None or not _same(record.mark, _read(ctx)):
            users.add(UNKNOWN)
        if not users and ctx.results_unsaved:
            users.add(UNKNOWN)
    return frozenset(users)


# ── Works and their notes of use ──────────────────────────────────────────────


@dataclass(eq=False)
class _Note:
    """One work's (or, with no work, one save's) use of a context or a key.

    The context is held weakly: a note keeps no network in memory, and it can
    not come to stand for another object."""

    work: Work | None
    ctx: weakref.ref | None = None
    key: str | None = None
    # Another user worked on this context while the note stood.
    shared: bool = False

    def of(self, ctx) -> bool:
        return self.ctx is not None and self.ctx() is ctx


_NOTES_LOCK = threading.Lock()
_NOTES: list[_Note] = []


class Work:
    """One request, turn, call or run, until its last holder is done."""

    def __init__(self, user_id: str | None = None) -> None:
        self.user_id = user_id
        # An edit counter met a marked context (`report`). An attribute of a
        # shared object, because a value a handler sets in a context variable
        # is lost with the handler's thread.
        self.reported = False
        self._holders = 1
        self._ended = False

    def name(self) -> str:
        return UNKNOWN if self._ended or self.user_id is None else self.user_id

    def use(self, ctx) -> None:
        """Note that this work uses ``ctx``."""
        if not hasattr(ctx, "edits") or self._ended:  # no context, or a stand-in
            return
        if _note_of(self, ctx) is not None:
            return
        with ctx.edits.lock:
            _settle(ctx, None)  # from before this work
        note = _Note(self, weakref.ref(ctx))
        with _NOTES_LOCK:
            for other in _NOTES:
                if (
                    other.of(ctx)
                    and other.work is not None
                    and (self.user_id is None or other.work.user_id != self.user_id)
                ):
                    other.shared = note.shared = True
            _NOTES.append(note)

    def use_key(self, key: str) -> None:
        """Note that this work uses the project with registry key ``key``."""
        with _NOTES_LOCK:
            if not self._ended and not any(
                n.work is self and n.key == key for n in _NOTES
            ):
                _NOTES.append(_Note(self, key=key))

    @contextlib.contextmanager
    def held(self):
        """Keep the work going for the block, also past `end`."""
        with _NOTES_LOCK:
            live = not self._ended
            self._holders += live
        try:
            yield
        finally:
            if live:
                self.end()

    def end(self) -> None:
        """One holder is done. The last one ends the work and its notes."""
        with _NOTES_LOCK:
            self._holders -= 1
            if self._holders > 0:
                return
            mine = [n for n in _NOTES if n.work is self]
        try:
            for note in mine:
                ctx = note.ctx() if note.ctx is not None else None
                if ctx is not None:
                    with ctx.edits.lock:
                        _settle(ctx, note)
        except Exception:  # noqa: BLE001 — the notes go whatever happens
            logger.exception("could not settle the edit record of a finished request")
        finally:
            with _NOTES_LOCK:
                self._ended = True
                _NOTES[:] = [n for n in _NOTES if n.work is not self]

    def met_replaced(self) -> bool:
        """Whether this work met a context that another work replaced."""
        with _NOTES_LOCK:
            used = [n.ctx() for n in _NOTES if n.work is self and n.ctx is not None]
        return self.reported or any(
            replaced(ctx, but=self) for ctx in used if ctx is not None
        )


_WORK: ContextVar[Work | None] = ContextVar("project_context_work", default=None)


def current() -> Work | None:
    return _WORK.get()


def _note_of(work: Work | None, ctx) -> _Note | None:
    if work is None:
        return None
    with _NOTES_LOCK:
        return next((n for n in _NOTES if n.work is work and n.of(ctx)), None)


@contextlib.contextmanager
def working(user_id: str | None = None, ctx=None):
    """A `Work` for the block, bound to the current context variables."""
    work = Work(user_id)
    token = _WORK.set(work)
    try:
        work.use(ctx)
        yield work
    finally:
        _WORK.reset(token)
        work.end()


def follow(ctx) -> None:
    """The current work went on to ``ctx``. It keeps its earlier notes: a turn
    still writes its record where it began."""
    work = _WORK.get()
    if work is not None:
        work.use(ctx)


def hold_current():
    """`Work.held` of the current work, for a thread the caller may leave behind."""
    work = _WORK.get()
    return work.held() if work is not None else contextlib.nullcontext()


def note_save(key: str | None, ctx):
    """Note a save of project ``key`` that is about to run; `drop_note` ends it."""
    note = _Note(_WORK.get(), weakref.ref(ctx), key)
    with _NOTES_LOCK:
        _NOTES.append(note)
    return note


def drop_note(note) -> None:
    with _NOTES_LOCK:
        _NOTES[:] = [n for n in _NOTES if n is not note]


@contextlib.contextmanager
def saving(ctx):
    """Note the save of ``ctx`` for the block."""
    try:
        note = note_save(ctx.registry_key, ctx)
    except (AttributeError, TypeError):  # a stand-in: no key, or not weakly held
        note = None
    try:
        yield
    finally:
        if note is not None:
            drop_note(note)


def in_use(ctx=None, *, key: str | None = None, but: Work | None = None) -> bool:
    """Whether a request, turn, run or save other than ``but`` uses the context
    or the project key. Notes that cannot be read count as use."""
    try:
        with _NOTES_LOCK:
            return any(
                (but is None or n.work is not but)
                and (
                    (ctx is not None and n.of(ctx))
                    or (key is not None and n.key == key)
                )
                for n in _NOTES
            )
    except Exception:  # noqa: BLE001
        logger.exception("could not read the notes of use")
        return True


# ── The marks ─────────────────────────────────────────────────────────────────


def replaced(ctx, *, but: Work | None = None) -> bool:
    """Whether ``ctx`` was replaced, or is being replaced, by a work other than
    ``but``. The marks are set under `PyPSAService._registry_lock`."""
    marks = (getattr(ctx, "retired_by", None), getattr(ctx, "replacing_by", None))
    return any(mark is not None and (but is None or mark is not but) for mark in marks)


def report(ctx) -> None:
    """Tell the current work that it changed a marked context. Never raises:
    solve and study workers count their changes too."""
    work = _WORK.get()
    if work is not None and replaced(ctx, but=work):
        work.reported = True


def refusal_detail() -> dict:
    return {"error_kind": "project_context_replaced", "message": MESSAGE}


def _refusal() -> Exception:
    from fastapi import HTTPException

    return HTTPException(409, refusal_detail())


def refuse_replaced(ctx, *, but: Work | None = None) -> None:
    """Raise the 409 when ``ctx`` is marked. It is reported too, so a caller that
    goes on without this part still ends with the refusal."""
    if replaced(ctx, but=but):
        work = _WORK.get()
        if work is not None:
            work.reported = True
        raise _refusal()


# ── The HTTP side ─────────────────────────────────────────────────────────────

#: The ways out of a marked context, and nothing else. A route that is not
#: listed is refused.
WAYS_OUT = frozenset(
    {
        ("POST", "/api/projects/{project_id}/activate"),
        ("DELETE", "/api/projects/{project_id}/lock"),
        ("POST", "/api/projects/from_template/{template_id}"),
        ("POST", "/api/projects/import_bundle"),
        ("POST", "/api/projects/import-folder"),
        ("POST", "/api/model-import/preview"),
        ("POST", "/api/model-import/import"),
        ("POST", "/api/workbook/preview"),
        ("POST", "/api/workbook/import"),
        ("POST", "/api/network/reset"),  # New Project
        ("POST", "/api/auth/logout"),
        ("POST", "/api/auth/change-password"),
        ("POST", "/api/chat/{session_id}/abort"),  # stop a running turn
    }
)

#: The same for the assistant's tools.
TOOLS_OUT = frozenset(
    {
        "activate_project",
        "load_project",
        "create_project_from_template",
        "import_project_bundle",
        "import_input_workbook",
        "reset_network",
    }
)


def checked_tool(handler, tool_name: str):
    """A writing tool's handler that raises the 409 when the project it works
    on is marked, before it runs or once it has run. It holds the turn's work
    until it returns, also when the turn has stopped waiting for it."""

    @functools.wraps(handler)
    def run(*args, **kwargs):
        from services.pypsa_service import PyPSAService

        with hold_current():
            if tool_name in TOOLS_OUT:
                return handler(*args, **kwargs)
            work, ctx = _WORK.get(), PyPSAService.get_active_context()
            refuse_replaced(ctx, but=work)
            if work is not None:
                work.reported = False
            result = handler(*args, **kwargs)
            refuse_replaced(ctx, but=work)
            if work is not None and work.reported:
                raise _refusal()
            return result

    return run


def is_way_out(method: str, path: str) -> bool:
    parts = path.rstrip("/").split("/")
    for allowed, template in WAYS_OUT:
        wanted = template.split("/")
        if (
            allowed == method
            and len(wanted) == len(parts)
            and all(w == p or (w.startswith("{") and p) for w, p in zip(wanted, parts))
        ):
            return True
    return False


class ContextUseMiddleware:
    """A `Work` for every changing API request, until its handler, its thread
    and its streamed answer are done. ``main.undo_snapshot_middleware`` names
    the user and the context once it has resolved them."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] not in ("POST", "PUT", "PATCH", "DELETE")
            or not scope["path"].startswith("/api/")
        ):
            await self.app(scope, receive, send)
            return
        with working():
            await self.app(scope, receive, send)
