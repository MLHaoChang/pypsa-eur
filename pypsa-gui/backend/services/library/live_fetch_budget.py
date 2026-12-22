"""L4 live-fetch budgets and rate limits (security plan §10,
`.scratch/site-commercial-ux/l4-live-fetch-security-plan.md`).

Server-side and stored in the database (`live_fetch_usage`, migration 0018),
so they hold across workers and restarts; the in-memory bucket in
`harness/ratelimit.py` is not used. The caps are server configuration
(env `PYPSA_GUI_LIVE_FETCH_BUDGET_<NAME>`), never model input; an org can only
lower its own (`set_org_caps`).

- `reserve_fetch`: one per confirmed fetch, against the turn and chat caps.
- `reserve_hop`: one per request hop (first request, each redirect hop, each
  attachment), before its socket opens: one org request, the hop's byte cap,
  and the canonical host's rate slot (deployment-wide).
- `release`: after a hop, the unused bytes of its reservation; never more than
  was reserved, so the window can never sum below what was used.

Each reservation is one transaction that first serialises the org: on
Postgres `SELECT … FOR UPDATE` on the org's `live_fetch_org_budget` row (then
an advisory lock on the host, always in that order); on SQLite the write
transaction opens with `BEGIN IMMEDIATE`, which serialises every writer.
It sums the window, inserts only if the cap holds, and prunes org and host
rows older than 48 h. Any failure to read or write budget state refuses
(`state_unreadable`), never allows. Nothing here is wired to a caller beyond
`live_fetch.Fetcher` (GK B (104) B0).
"""

from __future__ import annotations

import math
import uuid
from collections.abc import Callable, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, fields as dc_fields
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, insert, select, text

from db.models import LiveFetchOrgBudget, LiveFetchUsage, Organization
from services.library import live_fetch_ledger as ledger
from services.library.live_fetch_policy import Refused

BUDGET_EXHAUSTED = "live_fetch_budget_exhausted"
RATE_LIMITED = "live_fetch_rate_limited"
WINDOW = timedelta(hours=24)
PRUNE_AFTER = timedelta(hours=48)  # the 0018 DELETE trigger's floor
# The budget prunes an hour past the trigger's floor, so a lock wait, the
# trigger's whole-second (SQLite) or transaction-start (Postgres) `now`, or a
# small clock skew never makes the prune hit the guard and refuse the fetch.
_PRUNE_MARGIN = timedelta(hours=1)
# Scopes in `live_fetch_usage.scope`. Turn and chat rows are a lifetime count
# and are never pruned; org and host rows are windowed and pruned after 48 h.
ORG, HOST, TURN, CHAT = "org", "host", "turn", "chat"
# The audit reason of a failed release (an audit row, not a tool error kind).
RELEASE_FAILED = "live_fetch_budget_release_failed"
# `BudgetRefused.budget` values.
BUDGETS = ("turn", "chat", "org_requests", "org_bytes", "host_rate", "state_unreadable")
_RESETS = {
    "turn": "on the next turn",
    "chat": "in a new chat",
    "org_bytes": "never: this hop's byte cap is over the org's cap",
}


@dataclass(frozen=True)
class Caps:
    """§10 defaults: server configuration only (env), never model input."""

    turn: int = 1
    chat: int = 10
    org_requests: int = 200
    org_bytes: int = 250 * 1024 * 1024
    host_interval: float = 2.0  # seconds between two requests to one host

    def __post_init__(self):
        for f in dc_fields(self):
            value = getattr(self, f.name)
            kinds = (int, float) if isinstance(f.default, float) else (int,)
            if isinstance(value, bool) or not isinstance(value, kinds):
                raise ValueError(f"live fetch budget {f.name} has the wrong type")
            if not (math.isfinite(value) and value > 0):
                raise ValueError(
                    f"live fetch budget {f.name} must be a positive number"
                )

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Caps:
        values = {}
        for f in dc_fields(cls):
            raw = env.get(f"PYPSA_GUI_LIVE_FETCH_BUDGET_{f.name.upper()}", "").strip()
            if raw:
                values[f.name] = type(f.default)(raw)
        return cls(**values)


class BudgetRefused(Refused):
    """A §10 refusal naming the budget and when it resets (UTC; None when it
    resets with the next turn or a new chat, or is unknown)."""

    def __init__(self, budget: str, resets_at: datetime | None = None):
        if budget not in BUDGETS:
            raise ValueError(budget)
        when = (
            resets_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            if resets_at is not None
            else _RESETS.get(budget, "unknown")
        )
        reason = RATE_LIMITED if budget == "host_rate" else BUDGET_EXHAUSTED
        super().__init__(reason, f"{budget} budget; resets {when}")
        self.budget = budget
        self.resets_at = resets_at


@dataclass(frozen=True)
class Reservation:
    id: uuid.UUID
    org_id: uuid.UUID
    bytes: int


def _utc(value: datetime) -> datetime:
    """SQLite hands datetimes back naive; every stored time is UTC."""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _now() -> datetime:
    return datetime.now(tz=UTC)


class Budget:
    """The §10 budgets for one deployment's caps, against the database."""

    def __init__(
        self,
        caps: Caps,
        sessions: ledger.SessionFactory | None = None,
        clock: Callable[[], datetime] = _now,
    ):
        self.caps = caps
        self.sessions = sessions
        self.clock = clock

    # -- the locked transaction -------------------------------------------------

    @contextmanager
    def _locked(self, org_id: uuid.UUID, host: str | None = None):
        """One serialised write transaction for `org_id` (and `host`)."""
        with ledger._sessions(self.sessions)() as db:
            engine = db.get_bind()
        if engine.dialect.name == "sqlite":
            with engine.connect() as conn:
                conn = conn.execution_options(isolation_level="AUTOCOMMIT")
                conn.exec_driver_sql("BEGIN IMMEDIATE")
                try:
                    caps = self._org_caps(conn, org_id, lock=False)
                    yield conn, caps
                except BaseException:
                    conn.exec_driver_sql("ROLLBACK")
                    raise
                conn.exec_driver_sql("COMMIT")
        else:
            with engine.begin() as conn:
                caps = self._org_caps(conn, org_id, lock=True)
                if host is not None:  # deployment-wide, after the org row
                    conn.execute(
                        text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
                        {"k": f"live_fetch_host:{host}"},
                    )
                yield conn, caps

    def _org_caps(self, conn, org_id: uuid.UUID, *, lock: bool) -> tuple[int, int]:
        """Take the org's lock row (creating it) and return its effective caps."""
        if (
            conn.execute(
                select(Organization.id).where(Organization.id == org_id)
            ).first()
            is None
        ):  # never rely on the FK pragma alone
            raise LookupError("no such org")
        table = LiveFetchOrgBudget.__table__
        dialect = conn.dialect.name
        if dialect == "sqlite":
            from sqlalchemy.dialects.sqlite import insert as dialect_insert
        else:
            from sqlalchemy.dialects.postgresql import insert as dialect_insert
        conn.execute(
            dialect_insert(table).values(org_id=org_id).on_conflict_do_nothing()
        )
        query = select(table.c.max_requests, table.c.max_bytes).where(
            table.c.org_id == org_id
        )
        if lock:
            query = query.with_for_update()
        lowered_requests, lowered_bytes = conn.execute(query).one()
        return (
            min(self.caps.org_requests, lowered_requests or self.caps.org_requests),
            min(self.caps.org_bytes, lowered_bytes or self.caps.org_bytes),
        )

    def _run(self, org_id, host, body):
        """`body(conn, caps, now)` in the locked transaction; any failure refuses."""
        if org_id is None:
            raise BudgetRefused("state_unreadable")
        try:
            with self._locked(org_id, host) as (conn, caps):
                now = self.clock().astimezone(UTC)
                # Only rows this transaction holds the lock for: the org's own
                # org rows, and the hop's host rows (no cross-org row locks,
                # so no deadlock on Postgres; GK B (106) review).
                u = LiveFetchUsage.__table__.c
                mine = (u.scope == ORG) & (u.org_id == org_id)
                if host is not None:
                    mine = mine | ((u.scope == HOST) & (u.scope_key == host))
                conn.execute(
                    delete(LiveFetchUsage.__table__).where(
                        u.created_at < now - PRUNE_AFTER - _PRUNE_MARGIN, mine
                    )
                )
                return body(conn, caps, now)
        except BudgetRefused:
            raise
        except Exception:  # noqa: BLE001 - unreadable budget state never allows
            raise BudgetRefused("state_unreadable") from None

    # -- sums ---------------------------------------------------------------------

    @staticmethod
    def _reserved(conn, org_id, scope: str, key: str, since: datetime | None):
        """Reservation rows of one scope key (with `since`, only in the window)."""
        u = LiveFetchUsage.__table__.c
        query = select(u.reservation_id, u.created_at, u.requests).where(
            u.org_id == org_id, u.scope == scope, u.scope_key == key, u.requests > 0
        )
        if since is not None:
            query = query.where(u.created_at > since)
        return conn.execute(query).all()

    @staticmethod
    def _net_bytes(conn, org_id, since: datetime) -> dict:
        """Bytes per reservation in the window, net of its releases. A release
        row counts only with its reservation (GK B (106) C1), so one whose
        reservation has left the window never pushes the sum below what is
        in it. A subquery, so no bound-variable limit applies."""
        u = LiveFetchUsage.__table__.c
        in_window = select(u.reservation_id).where(
            u.org_id == org_id,
            u.scope == ORG,
            u.scope_key == str(org_id),
            u.requests > 0,
            u.created_at > since,
        )
        found = conn.execute(
            select(u.reservation_id, func.sum(u.bytes))
            .where(
                u.org_id == org_id,
                u.scope == ORG,
                u.reservation_id.in_(in_window.scalar_subquery()),
            )
            .group_by(u.reservation_id)
        ).all()
        return {rid: int(total) for rid, total in found}

    @staticmethod
    def _insert(conn, ctx_org, now, rid, scope, key, requests, nbytes) -> None:
        conn.execute(
            insert(LiveFetchUsage.__table__).values(
                id=uuid.uuid4(),
                created_at=now,
                org_id=ctx_org,
                scope=scope,
                scope_key=key,
                reservation_id=rid,
                requests=requests,
                bytes=nbytes,
            )
        )

    # -- public -------------------------------------------------------------------

    def reserve_fetch(self, ctx: ledger.Context) -> uuid.UUID:
        """The turn and chat budgets, once per confirmed fetch."""
        if not ctx.turn_id or not ctx.chat_session_id:
            raise BudgetRefused("state_unreadable")

        def body(conn, _caps, now):
            if (
                len(self._reserved(conn, ctx.org_id, TURN, ctx.turn_id, None))
                >= self.caps.turn
            ):
                raise BudgetRefused("turn")
            if (
                len(self._reserved(conn, ctx.org_id, CHAT, ctx.chat_session_id, None))
                >= self.caps.chat
            ):
                raise BudgetRefused("chat")
            rid = uuid.uuid4()
            self._insert(conn, ctx.org_id, now, rid, TURN, ctx.turn_id, 1, 0)
            self._insert(conn, ctx.org_id, now, rid, CHAT, ctx.chat_session_id, 1, 0)
            return rid

        return self._run(ctx.org_id, None, body)

    def reserve_hop(self, ctx: ledger.Context, host: str, byte_cap: int) -> Reservation:
        """One org request, `byte_cap` org bytes and the host's rate slot."""
        if not host or byte_cap < 0:
            raise BudgetRefused("state_unreadable")
        org = ctx.org_id

        def body(conn, caps, now):
            max_requests, max_bytes = caps
            since = now - WINDOW
            rows = sorted(
                self._reserved(conn, org, ORG, str(org), since),
                key=lambda r: r.created_at,
            )
            over = sum(r.requests for r in rows) + 1 - max_requests
            if over > 0:
                raise BudgetRefused(
                    "org_requests", self._frees(rows, lambda r: r.requests, over)
                )
            net = self._net_bytes(conn, org, since)
            over = sum(net.values()) + byte_cap - max_bytes
            if over > 0:
                raise BudgetRefused(
                    "org_bytes",
                    self._frees(rows, lambda r: net.get(r.reservation_id, 0), over),
                )
            # The host rate is deployment-wide: every org's rows count.
            u = LiveFetchUsage.__table__.c
            last = conn.execute(
                select(func.max(u.created_at)).where(
                    u.scope == HOST, u.scope_key == host, u.requests > 0
                )
            ).scalar_one()
            interval = timedelta(seconds=self.caps.host_interval)
            if last is not None and _utc(last) > now - interval:
                raise BudgetRefused("host_rate", _utc(last) + interval)
            rid = uuid.uuid4()
            self._insert(conn, org, now, rid, ORG, str(org), 1, byte_cap)
            self._insert(conn, org, now, rid, HOST, host, 1, 0)
            return Reservation(rid, org, byte_cap)

        return self._run(org, host, body)

    def left(self, ctx: ledger.Context) -> dict:
        """What is left of each budget for the confirmation card (plan §9).

        Read-only: no lock, no lock-row insert, no usage row (GK B (106) P7).
        It can change before the user approves; the reservation at
        confirmation stays the check. Unreadable state raises BudgetRefused.
        """
        if ctx.org_id is None or not ctx.turn_id or not ctx.chat_session_id:
            raise BudgetRefused("state_unreadable")
        org = ctx.org_id
        try:
            with ledger._sessions(self.sessions)() as db:
                conn = db.connection()
                if db.get(Organization, org) is None:
                    raise LookupError("no such org")
                table = LiveFetchOrgBudget.__table__
                lowered = conn.execute(
                    select(table.c.max_requests, table.c.max_bytes).where(
                        table.c.org_id == org
                    )
                ).first()
                lowered_requests, lowered_bytes = lowered or (None, None)
                max_requests = min(
                    self.caps.org_requests, lowered_requests or self.caps.org_requests
                )
                max_bytes = min(
                    self.caps.org_bytes, lowered_bytes or self.caps.org_bytes
                )
                now = self.clock().astimezone(UTC)
                since = now - WINDOW
                turn = len(self._reserved(conn, org, TURN, ctx.turn_id, None))
                chat = len(self._reserved(conn, org, CHAT, ctx.chat_session_id, None))
                requests = sum(
                    r.requests for r in self._reserved(conn, org, ORG, str(org), since)
                )
                used_bytes = sum(self._net_bytes(conn, org, since).values())
                db.rollback()
        except Exception:  # noqa: BLE001 - unreadable budget state never allows
            raise BudgetRefused("state_unreadable") from None
        return {
            "as_of": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "turn": {"used": turn, "left": max(0, self.caps.turn - turn)},
            "chat": {"used": chat, "left": max(0, self.caps.chat - chat)},
            "org_requests": {
                "used": requests,
                "left": max(0, max_requests - requests),
                "max": max_requests,  # the card's "n of m" (an admin may lower it below used)
            },
            "org_bytes": {
                "used": used_bytes,
                "left": max(0, max_bytes - used_bytes),
            },
        }

    @staticmethod
    def _frees(rows, amount, need: int) -> datetime | None:
        """When enough reservations have left the window to free `need`
        (GK B (106) C8); None when the window alone can never free it."""
        freed = 0
        for row in rows:  # oldest first
            freed += amount(row)
            if freed >= need:
                return _utc(row.created_at) + WINDOW
        return None

    def release(self, reservation: Reservation, used: int) -> int:
        """Release the unused bytes of `reservation`; return the bytes released.

        The release is clamped to what the reservation still holds, so it can
        never take the sum below what was used.
        """
        if used < 0:
            raise ValueError("used bytes cannot be negative")

        def body(conn, _caps, now):
            u = LiveFetchUsage.__table__.c
            held = conn.execute(
                select(func.coalesce(func.sum(u.bytes), 0)).where(
                    u.org_id == reservation.org_id,
                    u.scope == ORG,
                    u.reservation_id == reservation.id,
                )
            ).scalar_one()
            amount = min(int(held), reservation.bytes) - used
            if amount <= 0:
                return 0
            self._insert(
                conn,
                reservation.org_id,
                now,
                reservation.id,
                ORG,
                str(reservation.org_id),
                0,
                -amount,
            )
            return amount

        return self._run(reservation.org_id, None, body)


def check_org_caps(max_requests: int | None, max_bytes: int | None, caps: Caps) -> None:
    """A cap is a positive whole number at most the deployment's, or None."""
    for value, ceiling in (
        (max_requests, caps.org_requests),
        (max_bytes, caps.org_bytes),
    ):
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError("an org cap is a positive whole number")
        if value > ceiling:
            raise ValueError("an org cap cannot exceed the deployment's")


def set_org_caps(
    org_id: uuid.UUID,
    max_requests: int | None,
    max_bytes: int | None,
    caps: Caps,
    sessions: ledger.SessionFactory | None = None,
) -> None:
    """An org admin lowers the org's caps (route: live_fetch_admin). Never above `caps`."""
    check_org_caps(max_requests, max_bytes, caps)
    with ledger._sessions(sessions)() as db:
        row = db.get(LiveFetchOrgBudget, org_id)
        if row is None:
            row = LiveFetchOrgBudget(org_id=org_id)
            db.add(row)
        row.max_requests, row.max_bytes = max_requests, max_bytes
        db.commit()
