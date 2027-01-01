"""Add private requests to edit a project.

Revision ID: 0020_project_edit_requests
Revises: 0019_egress_channels
"""

import sqlalchemy as sa
from alembic import op

revision = "0020_project_edit_requests"
down_revision = "0019_egress_channels"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "project_edit_requests",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "project_id",
            sa.Uuid(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("asked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "decided_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "state IN ('open', 'accepted', 'refused')",
            name="ck_project_edit_requests_state",
        ),
        sa.UniqueConstraint("project_id", "user_id"),
    )


def downgrade() -> None:
    op.drop_table("project_edit_requests")
