from __future__ import annotations

import itertools
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from collections import deque
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone

MAX_ENTRIES = 500

@dataclass
class LogEntry:
    id: int
    timestamp: str
    action: str           # 'add' | 'update' | 'delete' | 'undo' | 'import' | 'export' | 'save' | 'load' | 'timeseries'
    component_type: str   # 'Bus', 'Generator', 'Network', 'Project', …
    name: str
    description: str
    # The organization, project and author the entry belongs to. No project: it
    # was made on a draft. No author: a background run wrote it.
    org_id: str | None = field(default=None)
    project_id: str | None = field(default=None)
    user_id: str | None = field(default=None)

_entries: deque[LogEntry] = deque(maxlen=MAX_ENTRIES)
# `itertools.count` is thread-safe at the C level (the increment-and-return
# happens under the GIL as a single bytecode pair), so two concurrent log
# callers — solver-worker thread + middleware audit thread — never produce
# duplicate ids. The previous `_counter += 1` was two separate bytecodes
# and could collide under thread interleaving, causing the History tab's
# id-keyed React Query cache to silently drop a real entry.
#
# STEP 3 NOTE: this is a PER-PROCESS counter. Once more than one replica
# writes entries, ids collide across replicas and the History timeline cannot
# be ordered. Step 3 replaces it with a DB sequence; nothing here should start
# depending on the id being globally unique before then.
_id_seq = itertools.count(1)
# Append + counter ARE atomic individually, but `id=next(_id_seq)` followed
# by `_entries.append(...)` is two ops — without a lock, two threads can
# interleave such that the deque order doesn't match the id sequence. Lock
# the pair so the History timeline reads chronologically.
_lock = threading.Lock()
# A preview runs a native handler on an isolated copy (harness/edit_card.py);
# what it would log never happened.
_SUPPRESSED: ContextVar[bool] = ContextVar("change_log_suppressed", default=False)


@contextmanager
def suppressed():
    token = _SUPPRESSED.set(True)
    try:
        yield
    finally:
        _SUPPRESSED.reset(token)


# The organization and project the entries belong to, bound by code that works on
# a project other than the active one: the solve queue around its write-back
# (its thread has no request, so the active context there is the process
# foreground, SQ-FG), a save under another name, a read into a private context.
_OWNER: ContextVar[tuple[str | None, str | None] | None] = ContextVar(
    "change_log_owner", default=None
)
# The signed-in user of the request, bound by `main`'s session middleware.
_AUTHOR: ContextVar[str | None] = ContextVar("change_log_author", default=None)
# The author of what the server writes on its own account, over the other two:
# `(user id,)`, or `(None,)` for nobody.
_WRITTEN_BY: ContextVar[tuple[str | None] | None] = ContextVar(
    "change_log_written_by", default=None
)


@contextmanager
def owning_project(org_id, project_id):
    """Entries written inside belong to this project (None: to no project)."""
    token = _OWNER.set((_text(org_id), _text(project_id)))
    try:
        yield
    finally:
        _OWNER.reset(token)


@contextmanager
def written_by(user_id):
    """Entries written inside have this author (None: nobody), whoever's request
    or turn is running: a queued job's requester, nobody for an eviction."""
    token = _WRITTEN_BY.set((_text(user_id),))
    try:
        yield
    finally:
        _WRITTEN_BY.reset(token)


def owner_bound() -> bool:
    return _OWNER.get() is not None


def owner_of(project) -> dict[str, str]:
    """`log`'s owner arguments for a project row."""
    return {"org_id": str(project.org_id), "project_id": str(project.id)}


def set_author(user_id) -> None:
    _AUTHOR.set(_text(user_id))


def _text(value) -> str | None:
    return None if value is None else str(value)


def _default_owner(ctx) -> tuple[str | None, str | None]:
    bound = _OWNER.get()
    if bound is not None:
        return bound
    try:
        from services.pypsa_service import PyPSAService

        ctx = ctx or PyPSAService.get_active_context()
        return _text(ctx.org_id), _text(ctx.project_uuid)
    except Exception:  # noqa: BLE001 — the audit log must never break a mutation
        return None, None


def _author() -> str | None:
    """The author bound by `written_by`, else the person an assistant turn acts
    for, else the request's user."""
    bound = _WRITTEN_BY.get()
    if bound is not None:
        return bound[0]
    try:
        from services.chat_tools import acting_user_id

        return acting_user_id() or _AUTHOR.get()
    except Exception:  # noqa: BLE001 — the audit log must never break a mutation
        return _AUTHOR.get()


def log(
    action: str,
    component_type: str,
    name: str,
    description: str,
    org_id: str | None = None,
    project_id: str | None = None,
    ctx=None,
) -> None:
    """Record one entry. It belongs to `org_id`/`project_id` when either is
    given, else to the owner bound by `owning_project`, else to the project of
    `ctx` (default: the active context)."""
    if _SUPPRESSED.get():
        return
    if org_id is None and project_id is None:
        org_id, project_id = _default_owner(ctx)
    user_id = _author()

    def append() -> None:
        with _lock:
            # Taken with the id, at the append (AA 49): a deferred entry is
            # stamped at its commit, so History's times keep the ids' order.
            _entries.append(LogEntry(
                id=next(_id_seq),
                timestamp=datetime.now(tz=timezone.utc).isoformat(),
                action=action,
                component_type=component_type,
                name=name,
                description=description,
                org_id=_text(org_id),
                project_id=_text(project_id),
                user_id=user_id,
            ))

    # AA 49: inside a chat row write's backup/restore gate the entry waits for
    # the commit, so a rolled-back call leaves no "Deleted X" behind. Anywhere
    # else (HTTP routes, unstaged writes) it is appended at once.
    from harness import write_gate

    if not write_gate.defer_log(append):
        append()


def _belongs(entry: LogEntry, project_id: str | None, user_id: str | None) -> bool:
    if project_id is not None:
        return entry.project_id == project_id
    return entry.project_id is None and user_id is not None and entry.user_id == user_id


def _newest_first(keep) -> list[dict]:
    with _lock:
        # Snapshot the deque under the lock so a concurrent append doesn't
        # race with the reverse-iteration below.
        snap = list(_entries)
    return [asdict(e) for e in reversed(snap) if keep(e)]


def entries_for(project_id: str | None, user_id: str | None) -> list[dict]:
    """The project's entries, or without a project the user's own draft entries."""
    return _newest_first(lambda e: _belongs(e, project_id, user_id))


def clear_for(project_id: str | None, user_id: str | None) -> None:
    """Drop exactly the entries `entries_for` returns."""
    with _lock:
        kept = [e for e in _entries if not _belongs(e, project_id, user_id)]
        _entries.clear()
        _entries.extend(kept)


def adopt_draft(project) -> None:
    """The author's draft entries become this project's: their draft was saved as it."""
    user_id = _author()
    owner = owner_of(project)
    with _lock:
        for i, e in enumerate(_entries):
            if _belongs(e, None, user_id):
                _entries[i] = replace(e, **owner)


def clear_draft() -> None:
    """Drop the author's draft entries: a new draft starts with an empty history."""
    clear_for(None, _author())


def get_all() -> list[dict]:
    """Every entry. For tests; no route calls it."""
    return _newest_first(lambda e: True)


def clear() -> None:
    """Drop every entry. For test setup and the in-process reset helpers."""
    with _lock:
        _entries.clear()
