"""L4 live fetch: switches, org hosts and the append-only audit (security plan §2, §3, §8).

Every function opens its own session and commits, so an audit row is durable
before the caller's next step (the attempt row before the socket, GK B (103)
ruling 4). The module writes audit rows and never updates or deletes them.
URLs are stored only through `redact_url`, keyed with a server secret held
outside the database (GK B (104) B4).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, UTC
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import delete as _sql_delete, select

from db.models import LiveFetchAudit, LiveFetchOrgHost, LiveFetchSettings, Organization
from services.library import live_fetch_policy as policy

AUDIT_KEY_ENV = "PYPSA_GUI_LIVE_FETCH_AUDIT_KEY"
AUDIT_KEY_FILE_ENV = "PYPSA_GUI_LIVE_FETCH_AUDIT_KEY_FILE"
AUDIT_KEY_FILE = "live-fetch-audit.key"
AUDIT_FAILED = "live_fetch_audit_failed"
_MIN_KEY = 32
_MAX_PARAMS = 2000

SessionFactory = Callable[[], object]


def _sessions(factory: SessionFactory | None):
    if factory is not None:
        return factory
    from db import session as db_session

    return db_session.SessionLocal


def _now() -> datetime:
    return datetime.now(tz=UTC)


# --- the audit key (B4) ------------------------------------------------------


def audit_key(env: Mapping[str, str]) -> bytes | None:
    """The HMAC key for query strings, or None (K1 then refuses).

    A server deployment never makes one: it comes from the environment or an
    operator key file, so every replica hashes alike. Only the explicit dev or
    local-mode flag makes a per-install file. It must differ from SECRET_KEY.
    """
    from services import secret_key

    key = env.get(AUDIT_KEY_ENV, "").strip()
    if not key and env.get(AUDIT_KEY_FILE_ENV, "").strip():
        try:
            key = (
                Path(env[AUDIT_KEY_FILE_ENV].strip())
                .read_text(encoding="ascii")
                .strip()
            )
        except (OSError, UnicodeError):
            return None
    if not key and secret_key._flagged(dict(env)):
        import app_paths

        try:
            key = secret_key.load_or_create(app_paths.app_data_dir() / AUDIT_KEY_FILE)
        except secret_key.SecretKeyError:
            return None
    if len(key) < _MIN_KEY or key in _secret_keys(env):
        return None
    return key.encode("utf-8")


def _secret_keys(env: Mapping[str, str]) -> set[str]:
    """SECRET_KEY as the environment and the app settings hold it (B4: must differ)."""
    keys = {env.get("SECRET_KEY", "").strip()}
    try:
        from settings import get_settings

        keys.add(str(get_settings().secret_key).strip())
    except Exception:  # noqa: BLE001 - settings unreadable: the env value still counts
        pass
    return keys - {""}


def redact_url(url: str | None, key: bytes) -> str | None:
    """`url` with its query and fragment replaced by `?q=<HMAC-SHA256 of the query>`."""
    if url is None:
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        parts = None
    if parts is None or not (parts.scheme and parts.netloc):
        base, _, query = url.partition("?")
        base = base.partition("#")[0]
        query = query.partition("#")[0]
        if "@" in base:  # never store userinfo: everything up to the last `@` goes
            scheme = re.match(r"[A-Za-z][A-Za-z0-9+.-]*://", base)
            prefix = (
                scheme.group(0) if scheme and scheme.end() <= base.rindex("@") else ""
            )
            base = prefix + "<userinfo>@" + base.rsplit("@", 1)[1]
    else:
        netloc = parts.netloc
        if "@" in netloc:
            netloc = "<userinfo>@" + netloc.rsplit("@", 1)[1]
        base, query = (
            urlunsplit((parts.scheme, netloc, parts.path, "", "")),
            parts.query,
        )
    if not query:
        return base
    digest = hmac.new(key, query.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{base}?q={digest}"


_URL_IN_TEXT = re.compile(r"[a-zA-Z][a-zA-Z0-9+.-]*://[^\s'\"<>]+")


def _redact_text(text: str | None, key: bytes) -> str | None:
    """Free text bound for an audit column: every URL in it through `redact_url`,
    then, if an `@` is left, everything up to the last `@` dropped (§8)."""
    if text is None:
        return None
    text = _URL_IN_TEXT.sub(lambda m: redact_url(m.group(0), key), text)
    if "@" in text:
        text = "<userinfo>@" + text.rsplit("@", 1)[1]
    return text


class RedactQueries(logging.Filter):
    """Rewrites every URL in a log record through `redact_url` (§8)."""

    def __init__(self, key: bytes):
        super().__init__()
        self._key = key

    def _redact(self, text: str) -> str:
        return _URL_IN_TEXT.sub(lambda m: redact_url(m.group(0), self._key), text)

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except (TypeError, ValueError):
            message = (
                f"{record.msg} {record.args!r}"  # repr-ok: log text, redacted below
            )
        record.msg, record.args = self._redact(message), ()
        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = self._redact(record.exc_text)
        return True


# --- switches and org hosts (§2, §3) -----------------------------------------


@dataclass(frozen=True)
class Switches:
    suspended: bool
    org_enabled: bool


def read_switches(
    org_id: uuid.UUID | None, sessions: SessionFactory | None = None
) -> Switches:
    """The two runtime keys, read fresh from the database (no cache)."""
    with _sessions(sessions)() as db:
        suspended = db.scalar(
            select(LiveFetchSettings.suspended).where(LiveFetchSettings.id == 1)
        )
        enabled = None
        if org_id is not None:
            enabled = db.scalar(
                select(Organization.live_fetch_enabled).where(Organization.id == org_id)
            )
    return Switches(bool(suspended), bool(enabled))


def set_suspended(
    value: bool, actor: uuid.UUID | None, sessions: SessionFactory | None = None
) -> None:
    """The deployment kill switch (super-admin; its route comes with PR4c)."""
    with _sessions(sessions)() as db:
        row = db.get(LiveFetchSettings, 1)
        if row is None:
            row = LiveFetchSettings(id=1, suspended=False, updated_at=_now())
            db.add(row)
        row.suspended, row.updated_by, row.updated_at = bool(value), actor, _now()
        db.commit()


def set_org_enabled(
    org_id: uuid.UUID, value: bool, sessions: SessionFactory | None = None
) -> None:
    """The org key (org admin or super-admin; its route comes with PR4c)."""
    with _sessions(sessions)() as db:
        org = db.get(Organization, org_id)
        if org is None:
            raise LookupError("no such org")
        org.live_fetch_enabled = bool(value)
        db.commit()


@dataclass(frozen=True)
class Context:
    """Who and where a fetch is for; every audit row carries it."""

    org_id: uuid.UUID | None
    user_id: uuid.UUID | None
    project_id: uuid.UUID | None = None
    chat_session_id: str | None = None
    turn_id: str | None = None
    tool_call_id: str | None = None


def save_org_hosts(
    ctx: Context,
    host_ids: Iterable[str],
    allow: policy.Allowlist,
    key: bytes,
    sessions: SessionFactory | None = None,
) -> None:
    """Store an org's enabled subset; an id not in the shipped list refuses, audited."""
    ids = sorted(set(host_ids))
    unknown = policy.unknown_host_ids(allow, ids)
    if unknown:
        refusal = policy.Refused(
            policy.HOST_NOT_ALLOWED, f"unknown host id at save: {unknown[0][:64]}"
        )
        record(
            ctx,
            "refused",
            key,
            reason=refusal.reason,
            detail=refusal.detail,
            allowlist_version=allow.version,
            sessions=sessions,
        )
        raise refusal
    with _sessions(sessions)() as db:
        db.execute(
            _sql_delete(LiveFetchOrgHost).where(LiveFetchOrgHost.org_id == ctx.org_id)
        )
        db.add_all(LiveFetchOrgHost(org_id=ctx.org_id, host_id=h) for h in ids)
        db.commit()


def load_org_hosts(
    ctx: Context,
    allow: policy.Allowlist,
    key: bytes,
    sessions: SessionFactory | None = None,
) -> frozenset[str]:
    """The org's enabled ids; a stored id the shipped list no longer has refuses, audited.

    Never silently dropped (T-ALLOW-02): the org admin must remove it.
    """
    with _sessions(sessions)() as db:
        ids = db.scalars(
            select(LiveFetchOrgHost.host_id).where(
                LiveFetchOrgHost.org_id == ctx.org_id
            )
        ).all()
    unknown = policy.unknown_host_ids(allow, ids)
    if unknown:
        refusal = policy.Refused(
            policy.HOST_NOT_ALLOWED, f"stored host id not shipped: {unknown[0][:64]}"
        )
        record(
            ctx,
            "refused",
            key,
            reason=refusal.reason,
            detail=refusal.detail,
            allowlist_version=allow.version,
            sessions=sessions,
        )
        raise refusal
    return frozenset(ids)


# --- the audit (§8) ----------------------------------------------------------


class AuditFailed(Exception):
    """An audit row could not be written; the fetch must not go on."""

    reason = AUDIT_FAILED


# "changed": an admin changed a setting (switch_key names it; live_fetch_admin).
DECISIONS = ("attempt", "allowed", "refused", "cut", "aborted", "changed")
# Which egress path a row is about (LG-21/LG-22, migration 0019): the L4 live
# lookup, open-web research in a study run, or the ENTSO-E day-ahead fetch.
CHANNELS = ("live_lookup", "research", "entsoe")


def record(
    ctx: Context,
    decision: str,
    key: bytes,
    *,
    attempt_id: uuid.UUID | None = None,
    url: str | None = None,
    params: Mapping | None = None,
    resolved_ips: Iterable[str] | None = None,
    proxy: str | None = None,
    sessions: SessionFactory | None = None,
    channel: str = "live_lookup",
    **fields,
) -> uuid.UUID:
    """Append one audit row in its own committed transaction; return its attempt id.

    Raises `AuditFailed` when the write does not commit.
    """
    if decision not in DECISIONS:
        raise ValueError(decision)
    if channel not in CHANNELS:
        raise ValueError(channel)
    attempt_id = attempt_id or uuid.uuid4()
    try:
        row = _row(
            ctx, decision, key, attempt_id, url, params, resolved_ips, proxy, fields
        )
        row.channel = channel
        with _sessions(sessions)() as db:
            db.add(row)
            db.commit()
    except Exception as exc:  # noqa: BLE001 - any failure means no audit row
        raise AuditFailed(type(exc).__name__) from None
    return attempt_id


def _row(
    ctx, decision, key, attempt_id, url, params, resolved_ips, proxy, fields
) -> LiveFetchAudit:
    params_json = (
        json.dumps(dict(params), sort_keys=True) if params is not None else None
    )
    if params_json is not None and len(params_json) > _MAX_PARAMS:
        params_json = json.dumps({"truncated": True})
    # Security review of #2901, finding (1): `detail` and every other free-text
    # column go through the same redaction as the URL.
    fields = {
        k: _redact_text(v, key) if isinstance(v, str) else v for k, v in fields.items()
    }
    return LiveFetchAudit(
        id=uuid.uuid4(),
        attempt_id=attempt_id,
        created_at=_now(),
        org_id=ctx.org_id,
        user_id=ctx.user_id,
        project_id=ctx.project_id,
        chat_session_id=ctx.chat_session_id,
        turn_id=ctx.turn_id,
        tool_call_id=ctx.tool_call_id,
        decision=decision,
        url=redact_url(url, key),
        proxy=redact_url(proxy, key),
        params_json=params_json,
        resolved_ips=json.dumps(sorted(resolved_ips))
        if resolved_ips is not None
        else None,
        egress_mode=fields.pop("egress_mode", "direct"),
        hop=fields.pop("hop", 0),
        **fields,
    )


def changed_row(
    ctx: Context,
    key: bytes,
    switch_key: str,
    detail: str,
    channel: str = "live_lookup",
) -> LiveFetchAudit:
    """An admin's setting change (decision `changed`), for the caller's own
    transaction, so the change and its row commit together (live_fetch_admin)."""
    if channel not in CHANNELS:
        raise ValueError(channel)
    row = _row(
        ctx,
        "changed",
        key,
        uuid.uuid4(),
        None,
        None,
        None,
        None,
        {"switch_key": switch_key, "detail": detail[:200]},
    )
    row.channel = channel
    return row


def rows_for_attempt(
    attempt_id: uuid.UUID, sessions: SessionFactory | None = None
) -> list[LiveFetchAudit]:
    """Read-only: the rows of one attempt, oldest first."""
    with _sessions(sessions)() as db:
        rows = db.scalars(
            select(LiveFetchAudit)
            .where(LiveFetchAudit.attempt_id == attempt_id)
            .order_by(LiveFetchAudit.created_at)
        ).all()
        db.expunge_all()
    return list(rows)
