"""LG-22: the audit and the two switches around the ENTSO-E day-ahead fetch.

`market_prices._download` is the one place a request leaves for ENTSO-E. Before
it runs, `Guard.run` writes an `attempt` row, re-reads the deployment switch
(`live_fetch_settings.market_prices_suspended`) and then the org switch
(`organizations.market_prices_fetch_enabled`) fresh from the database, and
refuses with an audited reason when either is off or unreadable. Every path
after the attempt row writes one closing row: `allowed`, `cut` (a refusal the
fetch itself raised) or `aborted` (anything else, re-raised).

Rows go to `live_fetch_audit` with `channel='entsoe'`. They carry the fixed
ENTSO-E base URL (no query), the zone and the year; the token is never passed
to this module, so no row can hold it.
"""

from __future__ import annotations

import logging
import os
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit

from sqlalchemy import select

from db.models import LiveFetchSettings, Organization
from services import market_prices
from services.library import live_fetch_admin as admin
from services.library import live_fetch_ledger as ledger

log = logging.getLogger(__name__)

CHANNEL = "entsoe"
TEMPLATE_ID = "entsoe_day_ahead"
KEY_ORG = "market_prices_org_enabled"
KEY_SUSPENDED = "market_prices_suspended"

REASON_SUSPENDED = "deployment_suspended"
REASON_ORG_OFF = "org_switch_off"
REASON_UNREADABLE = "switch_unreadable"
REASON_AUDIT = ledger.AUDIT_FAILED

# Without an operator audit key the free-text columns are still redacted, with
# a key nobody can read back: the rows hold no query and no credential anyway,
# and the fetch must keep working on a deployment that never set the key.
_EPHEMERAL_KEY = os.urandom(32)


_MESSAGES = {
    REASON_SUSPENDED: "Day-ahead price fetching is switched off for this instance.",
    REASON_ORG_OFF: "Day-ahead price fetching is switched off for your organization.",
    REASON_UNREADABLE: "The fetch switch could not be read, so nothing was fetched.",
    REASON_AUDIT: "The fetch could not be audited, so nothing was fetched.",
}


class Refused(market_prices.MarketPriceError):
    """A fetch refused before any request; `reason` is the audited literal."""

    def __init__(self, reason: str) -> None:
        kind = "audit_failed" if reason == REASON_AUDIT else "switched_off"
        super().__init__(kind, _MESSAGES[reason])
        self.reason = reason


@dataclass(frozen=True)
class Switches:
    suspended: bool
    org_enabled: bool


def read_switches(
    org_id: uuid.UUID | None, sessions: ledger.SessionFactory | None = None
) -> Switches:
    """Both keys, fresh from the database (no cache). No settings row means not
    suspended; no org (local mode) leaves the org key out. Raises when unreadable."""
    with ledger._sessions(sessions)() as db:
        suspended = db.scalar(
            select(LiveFetchSettings.market_prices_suspended).where(
                LiveFetchSettings.id == 1
            )
        )
        enabled: bool | None = True
        if org_id is not None:
            enabled = db.scalar(
                select(Organization.market_prices_fetch_enabled).where(
                    Organization.id == org_id
                )
            )
            if enabled is None:  # the org is gone: nothing to fetch for
                raise LookupError("no such org")
    return Switches(bool(suspended), bool(enabled))


class Guard:
    """The audited, switch-checked way to run one ENTSO-E download."""

    def __init__(
        self,
        ctx: ledger.Context,
        *,
        env: Mapping[str, str] | None = None,
        sessions: ledger.SessionFactory | None = None,
    ) -> None:
        self.ctx = ctx
        self.sessions = sessions
        self._env = os.environ if env is None else env

    def _key(self) -> bytes:
        return ledger.audit_key(self._env) or _EPHEMERAL_KEY

    def _row(self, decision: str, attempt: uuid.UUID, params: dict, **fields):
        return ledger.record(
            self.ctx,
            decision,
            self._key(),
            attempt_id=attempt,
            url=market_prices.BASE_URL,
            params=params,
            sessions=self.sessions,
            channel=CHANNEL,
            host=urlsplit(market_prices.BASE_URL).hostname,
            template_id=TEMPLATE_ID,
            **fields,
        )

    def run(self, zone: str, year: int, download: Callable[[], bytes]) -> bytes:
        params = {"zone": zone, "year": year}
        try:
            attempt = self._row("attempt", uuid.uuid4(), params)
        except ledger.AuditFailed:
            raise Refused(REASON_AUDIT) from None
        reason, key = None, None
        try:
            sw = read_switches(self.ctx.org_id, self.sessions)
        except Exception:  # noqa: BLE001 - an unreadable switch is off
            reason, key = REASON_UNREADABLE, None
        else:
            if sw.suspended:
                reason, key = REASON_SUSPENDED, KEY_SUSPENDED
            elif not sw.org_enabled:
                reason, key = REASON_ORG_OFF, KEY_ORG
        if reason is not None:
            self._close("refused", attempt, params, reason=reason, switch_key=key)
            raise Refused(reason)
        try:
            body = download()
        except Exception as exc:
            kind = getattr(exc, "kind", None)
            if kind is not None:
                self._close("cut", attempt, params, reason=str(kind)[:64])
            else:
                self._close("aborted", attempt, params, reason=type(exc).__name__[:64])
            raise
        except BaseException as exc:  # a cancel or exit still closes the attempt
            self._close("aborted", attempt, params, reason=type(exc).__name__[:64])
            raise
        self._close("allowed", attempt, params, bytes_read=len(body))
        return body

    def _close(self, decision: str, attempt: uuid.UUID, params: dict, **fields) -> None:
        try:
            self._row(decision, attempt, params, **fields)
        except ledger.AuditFailed:
            # The attempt row exists; a lost closing row must not throw away a
            # year of public prices already fetched, so it is logged loudly.
            log.error(
                "entsoe fetch closed without its %s audit row: org=%s zone=%s year=%s",
                decision,
                self.ctx.org_id,
                params["zone"],
                params["year"],
            )


# ── the switches' writers (each writes a `changed` row, channel 'entsoe') ──


def set_org_enabled(
    ctx: ledger.Context, value: bool, env, sessions=None
) -> admin.Result:
    def apply(db):
        org = db.get(Organization, ctx.org_id)
        if org is None:
            raise admin.NoOrg()
        old = bool(org.market_prices_fetch_enabled)
        org.market_prices_fetch_enabled = value
        return str(old).lower(), str(value).lower()

    return admin._audited(
        ctx, KEY_ORG, apply, env, off=not value, sessions=sessions, channel=CHANNEL
    )


def set_suspended(ctx: ledger.Context, value: bool, env, sessions=None) -> admin.Result:
    def apply(db):
        row = db.get(LiveFetchSettings, 1)
        if row is None:
            row = LiveFetchSettings(id=1, suspended=False, updated_at=ledger._now())
            db.add(row)
            row.market_prices_suspended = False
        old = bool(row.market_prices_suspended)
        row.market_prices_suspended = value
        row.updated_by, row.updated_at = ctx.user_id, ledger._now()
        return str(old).lower(), str(value).lower()

    return admin._audited(
        ctx, KEY_SUSPENDED, apply, env, off=value, sessions=sessions, channel=CHANNEL
    )
