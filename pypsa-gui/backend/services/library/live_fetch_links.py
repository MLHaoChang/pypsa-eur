"""Server-held link ids for live fetch (SCU 05 L4 plan §9).

When a fetched page lists attachments, the dispatcher checks each link against
§3 and the org's enabled hosts and keeps the ones that pass here, under a
random id. The model sees the id, the host and the redacted path; it can
never type a URL a page suggested. An id is bound to (chat session, acting
user, org), lives `TTL` seconds and is consumed once, atomically
(GK B (106) P3). It is not bound to the turn it was found in: the user's
confirming turn can be the next one.

The store is in memory and fails closed: an id from a restarted worker, or one
issued on another worker of a multi-worker deployment, is unknown there and
refused. A named risk of PR4c1, not a security gap. It holds at most
`MAX_PER_SCOPE` ids per scope, `MAX_PER_USER` per user, `MAX_PER_ORG` per org
and `MAX_LINKS` in all, oldest out first.
"""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

TTL = 30 * 60.0  # seconds
MAX_LINKS = 500  # held ids, all scopes; the oldest go first past it
MAX_PER_SCOPE = 100  # held ids per (chat, user, org); that scope's oldest go first
MAX_PER_USER = 150  # held ids per user, all their chats; that user's oldest go first
MAX_PER_ORG = 200  # held ids per org, all its users; that org's oldest go first

Scope = tuple[str, str, str]  # (chat session id, user id, org id)


@dataclass(frozen=True)
class Link:
    url: str  # the validated URL (query in clear: server-held, never shown)
    host_id: str
    host: str
    operator: str
    path: str  # redacted for display: path plus the hashed query
    scope: Scope
    expires: float
    allowlist_version: str = ""  # the hosts file it passed; checked at use


class LinkStore:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._links: dict[str, Link] = {}

    def issue(
        self,
        scope: Scope,
        *,
        url: str,
        host_id: str,
        host: str,
        operator: str,
        path: str,
        allowlist_version: str = "",
    ) -> str:
        if not all(scope):
            raise ValueError("a link id needs a chat, a user and an org")
        link_id = "lnk_" + secrets.token_urlsafe(16)
        with self._lock:
            self._drop_expired()
            # Security review: one chat evicts its own ids before anyone else's,
            # and so does one user (many chats) and one org (many users), so no
            # tenant can push another's ids out under MAX_LINKS (GK F3).
            for limit, same in (
                (MAX_PER_SCOPE, lambda s: s == scope),
                (MAX_PER_USER, lambda s: s[1] == scope[1]),
                (MAX_PER_ORG, lambda s: s[2] == scope[2]),
            ):
                mine = [k for k, v in self._links.items() if same(v.scope)]
                for key in mine[: max(0, len(mine) - limit + 1)]:
                    del self._links[key]
            while len(self._links) >= MAX_LINKS:
                self._links.pop(next(iter(self._links)))
            self._links[link_id] = Link(
                url,
                host_id,
                host,
                operator,
                path,
                scope,
                self._clock() + TTL,
                allowlist_version,
            )
        return link_id

    def peek(self, link_id: object, scope: Scope) -> Link | None:
        """The link for the card, not consumed; None unless live and in scope."""
        with self._lock:
            return self._find(link_id, scope)

    def take(self, link_id: object, scope: Scope) -> Link | None:
        """Consume the link once. Another scope's attempt leaves it in place."""
        with self._lock:
            link = self._find(link_id, scope)
            if link is not None:
                del self._links[link_id]
            return link

    def _find(self, link_id: object, scope: Scope) -> Link | None:
        link = self._links.get(link_id) if isinstance(link_id, str) else None
        if link is None or link.expires <= self._clock() or link.scope != scope:
            return None
        return link

    def _drop_expired(self) -> None:
        now = self._clock()
        for key in [k for k, v in self._links.items() if v.expires <= now]:
            del self._links[key]


STORE = LinkStore()
