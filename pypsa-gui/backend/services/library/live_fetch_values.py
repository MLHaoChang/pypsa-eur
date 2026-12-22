"""Server-held parsed values of one live fetch (SCU 05 L4 PR4c3a, GK B (111)).

`live_fetch_tariff` puts the values the parser sandbox's parent validated here,
under the fetch's audit attempt id (`fetch_id`). The commercial apply reads
them back as its source (`document_values_commercial.source_document`), so a
number reaches the project only from this store, never from the model.

- Scope: (chat session, acting user, org) from the server's own context, never
  from arguments, plus the project the fetch ran in (GK B (111) V3): an entry
  is usable only in that project, in that chat, by that user.
- Lifetime: `TTL` seconds from the put, on the injected monotonic clock. Reads
  (`peek`) do not refresh it. `take` removes the entry under the store lock at
  the write step, so one fetch applies once (V1).
- Gone is uniform: unknown, expired, another chat, user, org or project, and
  already applied all read as None, and callers refuse with one literal detail
  (`GONE`), so a probe learns nothing (V2).
- Bounds as the link store's (`live_fetch_links`): per scope, user, org and in
  all, oldest out first, each org's `ORG_FLOOR` entries safe from another org's
  put. Per entry at most `MAX_VALUES` values, each quote at most
  `MAX_QUOTE_CHARS` characters (V7).

The store is in memory and fails closed: after a restart, or on another worker
of a multi-worker deployment, a fetch_id is unknown and refused
(`pypsa-gui/docs/live-fetch-operator.md`).
"""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

from services.document_values import MAX_CITATIONS, MAX_QUOTE_CHARS

TTL = 30 * 60.0  # seconds from the put
MAX_ENTRIES = 500  # all scopes; the oldest go first past it
MAX_PER_SCOPE = 100  # per (chat, user, org)
MAX_PER_USER = 150  # per user, all their chats
MAX_PER_ORG = 200  # per org, all its users
ORG_FLOOR = 100  # an org at or below it never loses an entry to another org's put
MAX_VALUES = MAX_CITATIONS  # values kept per entry: an apply cites at most this many
MAX_QUOTE_CHARS_KEPT = MAX_QUOTE_CHARS  # a longer quote cannot be cited, so it is cut

GONE = {
    "error_kind": "live_fetch_values_gone",
    "message": "These fetched values are no longer held: they expired, were "
    "applied already, or belong to another chat. Fetch the page again.",
}

Scope = tuple[str, str, str]  # (chat session id, user id, org id)

_SOURCE_KEYS = ("host", "operator", "path", "sha256", "fetched_at", "format")
_VALUE_KEYS = ("item_id", "period", "value", "unit", "source_value", "source_unit")


@dataclass(frozen=True)
class Entry:
    fetch_id: str
    scope: Scope
    project_id: str
    source: Mapping
    values: tuple[Mapping, ...]
    expires: float


def _value(v: Mapping) -> dict:
    out = {k: v[k] for k in _VALUE_KEYS}
    out["quote"] = str(v["quote"])[:MAX_QUOTE_CHARS_KEPT]
    return out


def _named(part: object) -> bool:
    """A real scope part: not empty, and not a missing id stringified (`_scope` turns
    None into "None"; Security at #3025)."""
    return part is not None and str(part).strip() not in ("", "None")


class ValueStore:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._entries: dict[str, Entry] = {}

    def put(
        self,
        fetch_id: str,
        scope: Scope,
        project_id: str,
        *,
        source: Mapping,
        values: Iterable[Mapping],
    ) -> bool:
        """Hold one fetch's values; False when the store is full of other orgs' floors."""
        if not (
            isinstance(fetch_id, str)
            and fetch_id
            and all(map(_named, (*scope, project_id)))
        ):
            raise ValueError(
                "an entry needs a fetch id, a chat, a user, an org and a project"
            )
        entry_values = tuple(_value(v) for v in list(values)[:MAX_VALUES])
        entry_source = {k: source[k] for k in _SOURCE_KEYS}
        with self._lock:
            self._drop_expired()
            self._entries.pop(fetch_id, None)
            for limit, same in (
                (MAX_PER_SCOPE, lambda s: s == scope),
                (MAX_PER_USER, lambda s: s[1] == scope[1]),
                (MAX_PER_ORG, lambda s: s[2] == scope[2]),
            ):
                mine = [k for k, v in self._entries.items() if same(v.scope)]
                for key in mine[: max(0, len(mine) - limit + 1)]:
                    del self._entries[key]
            while len(self._entries) >= MAX_ENTRIES:
                victim = self._global_victim(scope[2])
                if victim is None:
                    return False
                del self._entries[victim]
            self._entries[fetch_id] = Entry(
                fetch_id,
                scope,
                project_id,
                entry_source,
                entry_values,
                self._clock() + TTL,
            )
        return True

    def _global_victim(self, putter_org: str) -> str | None:
        """The oldest entry of the org above its floor holding the most, else the
        putter's own oldest, else None (dicts keep insertion order)."""
        held: dict[str, list[str]] = {}
        for key, entry in self._entries.items():
            held.setdefault(entry.scope[2], []).append(key)
        _org, keys = max(held.items(), key=lambda kv: len(kv[1]))
        if len(keys) > ORG_FLOOR:
            return keys[0]
        own = held.get(putter_org)
        return own[0] if own else None

    def peek(self, fetch_id: object, scope: Scope, project_id: str) -> Entry | None:
        """The entry for a preview or plan, not consumed; None unless live and in scope."""
        with self._lock:
            return self._find(fetch_id, scope, project_id)

    def take(self, fetch_id: object, scope: Scope, project_id: str) -> Entry | None:
        """Consume the entry once, at the write step. Another scope leaves it in place."""
        with self._lock:
            entry = self._find(fetch_id, scope, project_id)
            if entry is not None:
                del self._entries[entry.fetch_id]
            return entry

    def restore(self, entry: Entry) -> None:
        """Put a taken entry back when the write it was taken for refused; it keeps
        its own expiry, so an expired one is dropped at the next read."""
        with self._lock:
            self._entries.setdefault(entry.fetch_id, entry)

    def _find(self, fetch_id: object, scope: Scope, project_id: str) -> Entry | None:
        entry = self._entries.get(fetch_id) if isinstance(fetch_id, str) else None
        if (
            entry is None
            or entry.expires <= self._clock()
            or entry.scope != scope
            or entry.project_id != project_id
        ):
            return None
        return entry

    def _drop_expired(self) -> None:
        now = self._clock()
        for key in [k for k, v in self._entries.items() if v.expires <= now]:
            del self._entries[key]


STORE = ValueStore()


def request_scope() -> tuple[Scope, str] | None:
    """(scope, project id) of the current chat request from server state only, or
    None outside a chat turn, without an acting user, org or project (GK B (111)
    V3, V4). Writes nothing and audits nothing: a None is refused as `GONE`."""
    from services import chat_tools
    from services.library import live_fetch_tool

    try:
        session = chat_tools.chat_session()
        user = chat_tools.acting_user_id()
        active = live_fetch_tool._active()
        chat, org, project = (
            getattr(session, "session_id", None),
            active.org_id,
            active.project_uuid,
        )
    except Exception:  # noqa: BLE001 - no bound chat or project: no scope
        return None
    if not all(map(_named, (chat, user, org, project))):
        return None
    try:  # P2: still a member of the project's org at apply time
        if not live_fetch_tool._member(uuid.UUID(str(user)), uuid.UUID(str(org))):
            return None
    except Exception:  # noqa: BLE001 - an unreadable membership is no scope
        return None
    return (str(chat), str(user), str(org)), str(project)
