"""live fetch budgets and the append-only guard (SCU 05 L4 PR4b2)

Security plan §10 (`.scratch/site-commercial-ux/l4-live-fetch-security-plan.md`):
the append-only budget ledger `live_fetch_usage` (one row per reservation, one
negative row per release) and the org lock row `live_fetch_org_budget` (with
the org's lowered caps).

Security review of #2901, finding (4): a database-level append-only guard.
`live_fetch_audit` refuses every UPDATE and DELETE (and TRUNCATE on Postgres);
`live_fetch_usage` refuses every UPDATE, and a DELETE of any row but an org or
host row older than 48 h (the budget prunes only those, an hour later still;
chat and turn rows are a lifetime count and are never deleted). Retention pruning of
the audit table is an explicit operator step (see the operator doc).

Revision ID: 0018_live_fetch_budget
Revises: 0017_live_fetch
Create Date: 2026-12-19 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018_live_fetch_budget"
down_revision: str | None = "0017_live_fetch"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID = sa.Uuid(as_uuid=True)

# SQLite stores a UTC datetime as 'YYYY-MM-DD HH:MM:SS.ffffff', which sorts
# against datetime('now', ...) as text.
_SQLITE = (
    """CREATE TRIGGER live_fetch_audit_no_update BEFORE UPDATE ON live_fetch_audit
    BEGIN SELECT RAISE(ABORT, 'live_fetch_audit is append-only'); END""",
    """CREATE TRIGGER live_fetch_audit_no_delete BEFORE DELETE ON live_fetch_audit
    BEGIN SELECT RAISE(ABORT, 'live_fetch_audit is append-only'); END""",
    """CREATE TRIGGER live_fetch_usage_no_update BEFORE UPDATE ON live_fetch_usage
    BEGIN SELECT RAISE(ABORT, 'live_fetch_usage is append-only'); END""",
    """CREATE TRIGGER live_fetch_usage_no_delete BEFORE DELETE ON live_fetch_usage
    WHEN OLD.scope NOT IN ('org', 'host')
      OR OLD.created_at >= datetime('now', '-48 hours')
    BEGIN SELECT RAISE(ABORT, 'live_fetch_usage rows are pruned only after 48 h (org and host rows only)'); END""",
)
_SQLITE_TRIGGERS = (
    "live_fetch_audit_no_update",
    "live_fetch_audit_no_delete",
    "live_fetch_usage_no_update",
    "live_fetch_usage_no_delete",
)

_POSTGRES = (
    """CREATE FUNCTION live_fetch_append_only() RETURNS trigger
    LANGUAGE plpgsql AS $$
    BEGIN
        IF TG_OP = 'TRUNCATE' THEN
            RAISE EXCEPTION '% is append-only (TRUNCATE)', TG_TABLE_NAME;
        END IF;
        IF TG_OP = 'DELETE' AND TG_TABLE_NAME = 'live_fetch_usage'
           AND OLD.scope IN ('org', 'host')
           AND OLD.created_at < now() - interval '48 hours' THEN
            RETURN OLD;
        END IF;
        RAISE EXCEPTION '% is append-only (%)', TG_TABLE_NAME, TG_OP;
    END $$""",
    """CREATE TRIGGER live_fetch_audit_append_only
    BEFORE UPDATE OR DELETE ON live_fetch_audit
    FOR EACH ROW EXECUTE FUNCTION live_fetch_append_only()""",
    """CREATE TRIGGER live_fetch_audit_no_truncate
    BEFORE TRUNCATE ON live_fetch_audit
    FOR EACH STATEMENT EXECUTE FUNCTION live_fetch_append_only()""",
    """CREATE TRIGGER live_fetch_usage_append_only
    BEFORE UPDATE OR DELETE ON live_fetch_usage
    FOR EACH ROW EXECUTE FUNCTION live_fetch_append_only()""",
    """CREATE TRIGGER live_fetch_usage_no_truncate
    BEFORE TRUNCATE ON live_fetch_usage
    FOR EACH STATEMENT EXECUTE FUNCTION live_fetch_append_only()""",
)
_POSTGRES_DOWN = (
    "DROP TRIGGER IF EXISTS live_fetch_usage_no_truncate ON live_fetch_usage",
    "DROP TRIGGER IF EXISTS live_fetch_usage_append_only ON live_fetch_usage",
    "DROP TRIGGER IF EXISTS live_fetch_audit_no_truncate ON live_fetch_audit",
    "DROP TRIGGER IF EXISTS live_fetch_audit_append_only ON live_fetch_audit",
    "DROP FUNCTION IF EXISTS live_fetch_append_only()",
)


def upgrade() -> None:
    op.create_table(
        "live_fetch_usage",
        sa.Column("id", _UUID, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("org_id", _UUID, nullable=False),
        sa.Column("scope", sa.String(8), nullable=False),
        sa.Column("scope_key", sa.String(253), nullable=False),
        sa.Column("reservation_id", _UUID, nullable=False),
        sa.Column("requests", sa.Integer(), nullable=False),
        sa.Column("bytes", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_live_fetch_usage_created_at", "live_fetch_usage", ["created_at"]
    )
    op.create_index("ix_live_fetch_usage_org_id", "live_fetch_usage", ["org_id"])
    op.create_index(
        "ix_live_fetch_usage_reservation_id", "live_fetch_usage", ["reservation_id"]
    )
    op.create_table(
        "live_fetch_org_budget",
        sa.Column("org_id", _UUID, nullable=False),
        sa.Column("max_requests", sa.Integer(), nullable=True),
        sa.Column("max_bytes", sa.BigInteger(), nullable=True),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("org_id"),
    )
    dialect = op.get_bind().dialect.name
    statements = {"sqlite": _SQLITE, "postgresql": _POSTGRES}.get(dialect)
    if statements is None:  # never ship the tables without their guard
        raise RuntimeError(f"no append-only guard for the {dialect} dialect")
    for statement in statements:
        op.execute(statement)


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        for name in _SQLITE_TRIGGERS:
            op.execute(f"DROP TRIGGER IF EXISTS {name}")
    else:
        for statement in _POSTGRES_DOWN:
            op.execute(statement)
    op.drop_table("live_fetch_org_budget")
    op.drop_index("ix_live_fetch_usage_reservation_id", table_name="live_fetch_usage")
    op.drop_index("ix_live_fetch_usage_org_id", table_name="live_fetch_usage")
    op.drop_index("ix_live_fetch_usage_created_at", table_name="live_fetch_usage")
    op.drop_table("live_fetch_usage")
