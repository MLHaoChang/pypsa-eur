"""L4 live fetch, org admin (security plan §2, §8, §10; SCU 05 PR4c2, GK B (108)).

The settings an org admin or super-admin changes from the Admin page: the
deployment kill switch, the org key, the org's host subset and its lowered
caps. Every change appends one `changed` audit row naming the setting, the
actor and old -> new, in the same transaction as the change (K5). One
exception keeps the kill switches usable in an incident (Q1): switching OFF
commits first, in its own transaction, and a failed audit row after it is
logged and reported, never a reason to leave the switch on.

No chat tool reaches this module (plan §2; `not_via_chat.d/`, and the static
scan in `tests/test_live_fetch_admin.py`).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import and_, delete as _sql_delete, or_, select, update

from db.models import (
    LiveFetchAudit,
    LiveFetchOrgBudget,
    LiveFetchOrgHost,
    LiveFetchSettings,
    Organization,
)
from services.library import live_fetch_budget as budget
from services.library import live_fetch_ledger as ledger
from services.library import live_fetch_policy as policy

log = logging.getLogger(__name__)

CHANGED = "changed"
SETTINGS_MOVED = "live_fetch_settings_moved"
KEY_SUSPENDED = "suspended"
KEY_ORG_ENABLED = "org_enabled"
KEY_ORG_HOSTS = "org_hosts"
KEY_ORG_CAPS = "org_caps"
_DETAIL = 200
# Without an operator audit key, free text is still redacted, with a key
# nobody can read back (setting details carry no URL; this is belt and braces).
_EPHEMERAL_KEY = os.urandom(32)


class Moved(Exception):
    """K3: the settings changed since the read the write was built on."""

    reason = SETTINGS_MOVED


class NoOrg(Exception):
    """The actor's org no longer exists; nothing changed."""


class NotSaved(Exception):
    """A switch-off could not be written; nothing changed."""


@dataclass(frozen=True)
class Result:
    audit_failed: bool = False


def _key(env) -> bytes:
    return ledger.audit_key(env) or _EPHEMERAL_KEY


def _revision(*parts) -> str:
    raw = json.dumps(parts, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def hosts_revision(allowlist_version: str, ids: Iterable[str]) -> str:
    return _revision("hosts", allowlist_version, sorted(ids))


def caps_revision(max_requests: int | None, max_bytes: int | None) -> str:
    return _revision("caps", max_requests, max_bytes)


def hosts_detail(old: Iterable[str], new: Iterable[str], limit: int = _DETAIL) -> str:
    """`+a -b`, cut as `(N more)` within `limit` chars, never silently (K5)."""
    old, new = set(old), set(new)
    added, removed = sorted(new - old), sorted(old - new)
    parts = [f"+{h}" for h in added] + [f"-{h}" for h in removed]
    out: list[str] = []
    for i, part in enumerate(parts):
        rest = len(parts) - i
        tail = f" ({rest - 1} more)" if rest > 1 else ""
        if len(" ".join([*out, part])) + len(tail) > limit:
            return " ".join([*out, f"({rest} more)"])
        out.append(part)
    return " ".join(out) or "no change"


def hosts_change(old: Iterable[str], new: Iterable[str]) -> tuple[str, str]:
    """(old, new) for the audit row: the diff, and the count, whole within 200 chars."""
    count = f"{len(set(new))} hosts"
    return hosts_detail(old, new, _DETAIL - len(f" -> {count}")), count


def _lock_org(db, org_id) -> None:
    """Take the org's row lock first (K3): a second writer waits, then reads
    the first's committed settings, so a stale revision is refused, never lost.
    On SQLite the write takes the database's write lock the same way."""
    locked = db.execute(
        update(Organization)
        .where(Organization.id == org_id)
        .values(live_fetch_enabled=Organization.live_fetch_enabled)
        .execution_options(synchronize_session=False)
    )
    if locked.rowcount != 1:
        raise NoOrg()


def _audited(
    ctx: ledger.Context,
    switch_key: str,
    apply: Callable[[object], tuple[str, str]],
    env,
    *,
    off: bool,
    sessions: ledger.SessionFactory | None,
    channel: str = "live_lookup",
) -> Result:
    """Apply a change and its `changed` row (K5); OFF commits on its own (Q1).

    `apply(db)` changes the setting and returns (old, new) as text.
    """
    key = _key(env)
    factory = ledger._sessions(sessions)
    if not off:
        try:
            with factory() as db:
                if ctx.org_id is not None and switch_key != KEY_SUSPENDED:
                    _lock_org(db, ctx.org_id)
                old, new = apply(db)
                db.add(
                    ledger.changed_row(ctx, key, switch_key, f"{old} -> {new}", channel)
                )
                db.commit()
        except (Moved, NoOrg, ValueError, policy.Refused):
            raise
        except Exception as exc:  # noqa: BLE001 - nothing changed, fail closed
            raise ledger.AuditFailed(type(exc).__name__) from None
        return Result()
    try:
        with factory() as db:  # the OFF: its own transaction, committed first
            old, new = apply(db)
            db.commit()
    except NoOrg:
        raise
    except Exception as exc:  # noqa: BLE001 - the switch did not change
        raise NotSaved(type(exc).__name__) from None
    try:
        ledger.record(
            ctx,
            CHANGED,
            key,
            switch_key=switch_key,
            detail=f"{old} -> {new}"[:_DETAIL],
            sessions=sessions,
            channel=channel,
        )
    except ledger.AuditFailed:
        log.error(
            "live fetch %s switched off without an audit row: actor=%s org=%s %s -> %s",
            switch_key,
            ctx.user_id,
            ctx.org_id,
            old,
            new,
        )
        return Result(audit_failed=True)
    return Result()


def set_suspended(ctx, value: bool, env, sessions=None) -> Result:
    def apply(db):
        row = db.get(LiveFetchSettings, 1)
        if row is None:
            row = LiveFetchSettings(id=1, suspended=False, updated_at=ledger._now())
            db.add(row)
        old = bool(row.suspended)
        row.suspended, row.updated_by, row.updated_at = (
            value,
            ctx.user_id,
            ledger._now(),
        )
        return str(old).lower(), str(value).lower()

    return _audited(ctx, KEY_SUSPENDED, apply, env, off=value, sessions=sessions)


def set_org_enabled(ctx, value: bool, env, sessions=None) -> Result:
    def apply(db):
        org = db.get(Organization, ctx.org_id)
        if org is None:
            raise NoOrg()
        old = bool(org.live_fetch_enabled)
        org.live_fetch_enabled = value
        return str(old).lower(), str(value).lower()

    return _audited(ctx, KEY_ORG_ENABLED, apply, env, off=not value, sessions=sessions)


def save_hosts(
    ctx,
    host_ids: Iterable[str],
    revision: str,
    allow: policy.Allowlist,
    env,
    sessions=None,
) -> Result:
    """The org's subset of the shipped list; an unknown id refuses, audited."""
    ids = sorted(set(host_ids))
    unknown = policy.unknown_host_ids(allow, ids)
    if unknown:
        refusal = policy.Refused(
            policy.HOST_NOT_ALLOWED, f"unknown host id at save: {unknown[0][:64]}"
        )
        ledger.record(
            ctx,
            "refused",
            _key(env),
            reason=refusal.reason,
            detail=refusal.detail,
            allowlist_version=allow.version,
            sessions=sessions,
        )
        raise refusal

    def apply(db):
        old = db.scalars(
            select(LiveFetchOrgHost.host_id).where(
                LiveFetchOrgHost.org_id == ctx.org_id
            )
        ).all()
        if hosts_revision(allow.version, old) != revision:
            raise Moved()
        db.execute(
            _sql_delete(LiveFetchOrgHost).where(LiveFetchOrgHost.org_id == ctx.org_id)
        )
        db.add_all(LiveFetchOrgHost(org_id=ctx.org_id, host_id=h) for h in ids)
        return hosts_change(old, ids)

    return _audited(ctx, KEY_ORG_HOSTS, apply, env, off=False, sessions=sessions)


def set_caps(
    ctx,
    max_requests: int | None,
    max_bytes: int | None,
    revision: str,
    caps: budget.Caps,
    env,
    sessions=None,
) -> Result:
    """Lower the org's caps, never above the deployment's (ValueError)."""
    budget.check_org_caps(max_requests, max_bytes, caps)

    def apply(db):
        row = db.get(LiveFetchOrgBudget, ctx.org_id)
        old = (row.max_requests, row.max_bytes) if row is not None else (None, None)
        if caps_revision(*old) != revision:
            raise Moved()
        if row is None:
            row = LiveFetchOrgBudget(org_id=ctx.org_id)
            db.add(row)
        row.max_requests, row.max_bytes = max_requests, max_bytes
        return _caps_text(*old), _caps_text(max_requests, max_bytes)

    return _audited(ctx, KEY_ORG_CAPS, apply, env, off=False, sessions=sessions)


def _caps_text(max_requests, max_bytes) -> str:
    return f"requests={max_requests or 'deployment'} bytes={max_bytes or 'deployment'}"


# --- the read side ----------------------------------------------------------------


def state(
    org_id: uuid.UUID, allow: policy.Allowlist, caps: budget.Caps, env, sessions=None
) -> dict:
    """What the Admin page shows; nothing secret (the audit key only as set/unset)."""
    sw = ledger.read_switches(org_id, sessions)
    with ledger._sessions(sessions)() as db:
        ids = sorted(
            db.scalars(
                select(LiveFetchOrgHost.host_id).where(
                    LiveFetchOrgHost.org_id == org_id
                )
            ).all()
        )
        row = db.get(LiveFetchOrgBudget, org_id)
        org_caps = (
            (row.max_requests, row.max_bytes) if row is not None else (None, None)
        )
    return {
        "opted_in": env.get(policy.OPT_IN_ENV) == "1",
        "audit_key_set": ledger.audit_key(env) is not None,
        "suspended": sw.suspended,
        "org_enabled": sw.org_enabled,
        "allowlist_version": allow.version,
        "hosts": [
            {
                "id": h.id,
                "host": h.host,
                "country": h.country,
                "operator": h.operator,
                "selected": h.id in ids,
            }
            for h in sorted(allow.hosts.values(), key=lambda h: (h.country, h.host))
        ],
        # A stored id the shipped list no longer has: shown, never dropped (T-ALLOW-02).
        "stale_host_ids": policy.unknown_host_ids(allow, ids),
        "hosts_revision": hosts_revision(allow.version, ids),
        "caps": {
            "max_requests": org_caps[0],
            "max_bytes": org_caps[1],
            "deployment_requests": caps.org_requests,
            "deployment_bytes": caps.org_bytes,
        },
        "caps_revision": caps_revision(*org_caps),
    }


_AUDIT_FIELDS = (
    "id",
    "created_at",
    "user_id",
    "host",
    "template_id",
    "hop",
    "decision",
    "reason",
    "switch_key",
    "status",
    "bytes_read",
    "detail",
    "allowlist_version",
)


def audit_page(
    org_id: uuid.UUID,
    limit: int,
    before: datetime | None,
    before_id: uuid.UUID | None,
    sessions=None,
) -> list[dict]:
    """Newest first, own org only, stored (redacted) fields only (K6).

    The cursor is (time, id), so rows sharing a timestamp page stably.
    """
    query = select(LiveFetchAudit).where(LiveFetchAudit.org_id == org_id)
    if before is not None:
        if before_id is None:
            query = query.where(LiveFetchAudit.created_at < before)
        else:
            query = query.where(
                or_(
                    LiveFetchAudit.created_at < before,
                    and_(
                        LiveFetchAudit.created_at == before,
                        LiveFetchAudit.id < before_id,
                    ),
                )
            )
    query = query.order_by(LiveFetchAudit.created_at.desc(), LiveFetchAudit.id.desc())
    with ledger._sessions(sessions)() as db:
        found = db.scalars(query.limit(limit)).all()
        return [{f: _plain(getattr(r, f)) for f in _AUDIT_FIELDS} for r in found]


def _plain(value):
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value
