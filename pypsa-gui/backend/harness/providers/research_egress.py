"""
Open-web research egress: the host list, the switches and the audit rows
(LG-21 PR-1; GK B R3-R8 in
`.scratch/library-gap-implementation/issues/21-research-web-fetch-allowlist-audit-and-switch.md`).

- **Hosts.** `research_hosts.json` is a reviewed list of exact canonical
  hosts. It goes to the vendor as `allowed_domains` on both server tools, and
  every fetched page and search result whose final URL's canonical host is
  not exactly on it (no suffix or subdomain match) is dropped after the
  stream (`ResearchProvider`). Residual (GK B R4 (A)): the vendor's filter
  admits subdomains of a listed host and runs inside its own call, so pages
  on subdomains of a listed host can reach the model within the one vendor
  call. Such a page never becomes a source, never enters the fence or a
  later send, and its host is named on the step and in the audit row.
- **Switches** (`refusal`), read fresh at every send in this order: the
  deployment env `PYPSA_GUI_RESEARCH_OFF`, the deployment runtime suspend
  `live_fetch_settings.research_suspended`, the org's
  `organizations.research_fetch_enabled` (migration 0019, off by default).
  An unreadable switch refuses. No `live_fetch_settings` row reads as not
  suspended, as for live lookup: the row exists only once a super-admin
  has set a switch.
- **Audit** (`Audit`): an attempt row before each send (a failed write
  refuses the send) and an outcome row on every path after it, on
  `live_fetch_audit` with channel `research`. Rows hold hosts and counts,
  never a URL, query, page text or key.
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

HOSTS_FILE = Path(__file__).parent / "research_hosts.json"
OFF_ENV = "PYPSA_GUI_RESEARCH_OFF"
CHANNEL = "research"
VENDOR = "anthropic"  # `template_id` of every research row (GK B shape 1)
REFUSED = "research_switched_off"  # the SendRefused reason and the step's kind
# R3: `params_json` is capped at 2000 characters by the ledger, so the host
# lists are capped and the true totals ride beside them.
LIST_CAP = 5
HOST_CHARS = 100

# Each switch_key a refusal may carry, in check order.
DEPLOYMENT_OFF = "deployment_off"
DEPLOYMENT_SUSPENDED = "deployment_suspended"
ORG_UNRESOLVED = "org_unresolved"
ORG_DISABLED = "org_disabled"
SWITCH_UNREADABLE = "switch_unreadable"
AUDIT_UNAVAILABLE = "audit_unavailable"
NO_HOSTS = "no_hosts"


class HostsRefused(ValueError):
    """The host list is missing, malformed or holds a non-canonical entry."""


@dataclass(frozen=True)
class Hosts:
    version: str
    hosts: frozenset[str]

    def allows(self, host: str | None) -> bool:
        return host is not None and host in self.hosts


def load_hosts(path: Path = HOSTS_FILE) -> Hosts:
    """The reviewed host list. Every entry must already be its own canonical
    host: no wildcard, IP literal, port, path, upper case or trailing dot."""
    from services.library.live_fetch_policy import Refused, canonical_host

    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise HostsRefused(type(exc).__name__) from None
    if not isinstance(raw, dict):
        raise HostsRefused("not an object")
    version, hosts = raw.get("version"), raw.get("hosts")
    if not isinstance(version, str) or not version:
        raise HostsRefused("no version")
    if not isinstance(hosts, list) or not hosts:
        raise HostsRefused("no hosts")
    out = set()
    for entry in hosts:
        if not isinstance(entry, str) or any(c in entry for c in "*/:@ "):
            raise HostsRefused(f"bad host entry: {entry}")
        try:
            canonical = canonical_host(entry)
        except Refused:
            raise HostsRefused(f"bad host entry: {entry}") from None
        if canonical != entry:
            raise HostsRefused(f"host entry not canonical: {entry}")
        out.add(entry)
    return Hosts(version, frozenset(out))


def host_of(url: Any) -> str | None:
    """The canonical host of an https or http URL, or None. A URL with a
    backslash or userinfo is None (off-list): parsers disagree on its host
    (a backslash before `@www.iea.org` makes evil.com the host to a WHATWG parser), GK B (112)."""
    from services.library.live_fetch_policy import Refused, canonical_host

    if not isinstance(url, str) or "\\" in url:
        return None
    try:
        parts = urlsplit(url.strip())
        if "@" in parts.netloc:
            return None
        if parts.scheme.lower() not in ("https", "http"):
            return None
        host = parts.hostname
        return canonical_host(host) if host else None
    except (ValueError, Refused):
        return None


def _flag(env: Mapping[str, str], name: str) -> bool:
    from services.library.live_fetch_policy import flag

    return flag(env, name)


def refusal(
    org_id: uuid.UUID | None,
    env: Mapping[str, str],
    sessions: Callable[[], Any] | None = None,
) -> str | None:
    """The first switch that is off, as its switch_key, or None when research
    may send. Read fresh from the database on every call (no cache)."""
    if _flag(env, OFF_ENV):
        return DEPLOYMENT_OFF
    from sqlalchemy import select

    from db.models import LiveFetchSettings, Organization
    from services.library import live_fetch_ledger as ledger

    try:
        with ledger._sessions(sessions)() as db:
            suspended = db.scalar(
                select(LiveFetchSettings.research_suspended).where(
                    LiveFetchSettings.id == 1
                )
            )
            if suspended:
                return DEPLOYMENT_SUSPENDED
            if org_id is None:
                return ORG_UNRESOLVED
            enabled = db.scalar(
                select(Organization.research_fetch_enabled).where(
                    Organization.id == org_id
                )
            )
    except Exception:  # noqa: BLE001 - an unreadable switch is off
        return SWITCH_UNREADABLE
    if enabled is None:
        return ORG_UNRESOLVED
    return None if enabled else ORG_DISABLED


def org_of(project_id: Any, sessions: Callable[[], Any] | None = None):
    """The org of a project id, or None when it cannot be read."""
    from db.models import Project
    from services.library import live_fetch_ledger as ledger

    try:
        pid = uuid.UUID(str(project_id))
        with ledger._sessions(sessions)() as db:
            project = db.get(Project, pid)
            return project.org_id if project is not None else None
    except Exception:  # noqa: BLE001 - no org means research refuses
        return None


def _uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError):
        return None


def capped(hosts: Iterable[str]) -> list[str]:
    return [h[:HOST_CHARS] for h in sorted(set(hosts))[:LIST_CAP]]


@dataclass
class Audit:
    """One research turn's audit writer. `attempt()` before a send (raises
    `AuditFailed`), `outcome()` once after it on every path."""

    ctx: Any  # live_fetch_ledger.Context
    key: bytes
    hosts: Hosts
    cap_eur: float | None
    sessions: Callable[[], Any] | None = None
    _open: uuid.UUID | None = field(default=None, init=False)

    def _record(self, decision: str, *, attempt_id=None, params=None, **fields):
        from services.library import live_fetch_ledger as ledger

        return ledger.record(
            self.ctx,
            decision,
            self.key,
            attempt_id=attempt_id,
            params=params,
            sessions=self.sessions,
            channel=CHANNEL,
            egress_mode="vendor",
            template_id=VENDOR,
            allowlist_version=self.hosts.version,
            **fields,
        )

    def refused(self, switch_key: str) -> None:
        """One row for a send refused before any request (no attempt row)."""
        self._record(
            "refused",
            reason=REFUSED,
            switch_key=switch_key,
            params={"cap_eur": self.cap_eur},
        )

    def attempt(self) -> None:
        self._open = self._record("attempt", params={"cap_eur": self.cap_eur})

    def outcome(
        self,
        decision: str,
        *,
        hosts: Iterable[str] = (),
        off_list: Iterable[str] = (),
        fetch_count: int = 0,
        search_count: int = 0,
        reason: str | None = None,
    ) -> None:
        """The attempt's outcome row (same attempt id, same channel)."""
        attempt_id, self._open = self._open, None
        if attempt_id is None:
            return
        hosts, off_list = set(hosts), set(off_list)
        self._record(
            decision,
            attempt_id=attempt_id,
            reason=reason,
            params={
                "cap_eur": self.cap_eur,
                "hosts": capped(hosts),
                "host_total": len(hosts),
                "off_list_hosts": capped(off_list),
                "off_list_total": len(off_list),
                "fetch_count": int(fetch_count),
                "search_count": int(search_count),
            },
        )


@dataclass
class Gate:
    """What a research turn checks at every send: the switches, then the
    attempt row. `check()` returns the refusing switch_key or None."""

    org_id: uuid.UUID | None
    audit: Audit | None
    env: Mapping[str, str]
    sessions: Callable[[], Any] | None = None
    missing: str | None = None  # NO_HOSTS or AUDIT_UNAVAILABLE, set by gate_for

    def check(self) -> str | None:
        key = refusal(self.org_id, self.env, self.sessions) or self.missing
        if key is not None and self.audit is not None:
            try:
                self.audit.refused(key)
            except Exception:  # noqa: BLE001 - refused either way
                pass
        return key


def gate_for(
    task: Mapping[str, Any],
    *,
    session_id: str | None,
    turn_id: str,
    cap_eur: float | None,
    env: Mapping[str, str] | None = None,
    sessions: Callable[[], Any] | None = None,
    hosts_path: Path = HOSTS_FILE,
) -> tuple[Gate, Hosts | None]:
    """The turn's gate and host list from its task. A missing host list or
    audit key leaves the gate refusing (`no_hosts`, `audit_unavailable`)."""
    from services.library import live_fetch_ledger as ledger

    # The live environment, not a copy: the env switch is read at every send.
    env = os.environ if env is None else env
    org_id = org_of(task.get("project_id"), sessions)
    missing = None
    try:
        hosts = load_hosts(hosts_path)
    except HostsRefused:
        hosts, missing = None, NO_HOSTS
    key = ledger.audit_key(env)
    if key is None:
        missing = AUDIT_UNAVAILABLE
    ctx = ledger.Context(
        org_id,
        _uuid(task.get("owner_id")),
        _uuid(task.get("project_id")),
        session_id,
        turn_id,
        None,
    )
    audit = (
        None
        if key is None
        else Audit(ctx, key, hosts or Hosts("none", frozenset()), cap_eur, sessions)
    )
    return Gate(org_id, audit, env, sessions, missing), hosts
