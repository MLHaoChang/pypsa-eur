"""live fetch switches, org hosts and audit (SCU 05 L4 PR4b)

Security plan §2, §3, §8 (`.scratch/site-commercial-ux/l4-live-fetch-security-plan.md`):
the org key `organizations.live_fetch_enabled` (off for every existing org),
the deployment kill switch `live_fetch_settings`, the org's enabled subset of
the shipped allowlist `live_fetch_org_hosts`, and the append-only
`live_fetch_audit`. The budget tables come with PR4b2 (0018).

Revision ID: 0017_live_fetch
Revises: 0016_project_membership_role
Create Date: 2026-12-18 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017_live_fetch"
down_revision: str | None = "0016_project_membership_role"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID = sa.Uuid(as_uuid=True)


def upgrade() -> None:
    with op.batch_alter_table("organizations") as batch:
        batch.add_column(
            sa.Column(
                "live_fetch_enabled",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
    op.create_table(
        "live_fetch_settings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("suspended", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("updated_by", _UUID, nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "live_fetch_org_hosts",
        sa.Column("org_id", _UUID, nullable=False),
        sa.Column("host_id", sa.String(64), nullable=False),
        sa.PrimaryKeyConstraint("org_id", "host_id"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="CASCADE"),
    )
    op.create_table(
        "live_fetch_audit",
        sa.Column("id", _UUID, nullable=False),
        sa.Column("attempt_id", _UUID, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("org_id", _UUID, nullable=True),
        sa.Column("user_id", _UUID, nullable=True),
        sa.Column("project_id", _UUID, nullable=True),
        sa.Column("chat_session_id", sa.String(64), nullable=True),
        sa.Column("turn_id", sa.String(64), nullable=True),
        sa.Column("tool_call_id", sa.String(64), nullable=True),
        sa.Column("hop", sa.Integer(), nullable=False),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("host", sa.String(253), nullable=True),
        sa.Column("template_id", sa.String(64), nullable=True),
        sa.Column("params_json", sa.Text(), nullable=True),
        sa.Column("egress_mode", sa.String(8), nullable=False),
        sa.Column("resolved_ips", sa.Text(), nullable=True),
        sa.Column("pinned_ip", sa.String(64), nullable=True),
        sa.Column("proxy", sa.String(300), nullable=True),
        sa.Column("allowlist_version", sa.String(64), nullable=True),
        sa.Column("status", sa.Integer(), nullable=True),
        sa.Column("content_type", sa.String(128), nullable=True),
        sa.Column("bytes_read", sa.Integer(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("body_sha256", sa.String(64), nullable=True),
        sa.Column("decision", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(64), nullable=True),
        sa.Column("switch_key", sa.String(32), nullable=True),
        sa.Column("detail", sa.String(200), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_live_fetch_audit_attempt_id", "live_fetch_audit", ["attempt_id"]
    )
    op.create_index("ix_live_fetch_audit_org_id", "live_fetch_audit", ["org_id"])


def downgrade() -> None:
    op.drop_index("ix_live_fetch_audit_org_id", table_name="live_fetch_audit")
    op.drop_index("ix_live_fetch_audit_attempt_id", table_name="live_fetch_audit")
    op.drop_table("live_fetch_audit")
    op.drop_table("live_fetch_org_hosts")
    op.drop_table("live_fetch_settings")
    with op.batch_alter_table("organizations") as batch:
        batch.drop_column("live_fetch_enabled")
