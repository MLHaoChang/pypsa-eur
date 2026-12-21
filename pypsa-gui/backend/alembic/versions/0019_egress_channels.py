"""egress channels: research and ENTSO-E switches and the audit channel (LG-21 PR-0)

GK B's shared shape for LG-21 (open-web research in a study run) and LG-22
(the ENTSO-E day-ahead fetch). Both reuse the SCU 05 live-fetch store and add
no audit table:

- `live_fetch_audit.channel`: which egress path a row is about
  ('live_lookup' | 'research' | 'entsoe'). Every existing row is a live
  lookup, which the server default backfills.
- `organizations.research_fetch_enabled` (off) and
  `organizations.market_prices_fetch_enabled` (on: ENTSO-E works for every
  org today), beside `live_fetch_enabled`.
- `live_fetch_settings.research_suspended` and `market_prices_suspended`
  (off), the per-channel deployment kill switches beside `suspended`.

`live_fetch_audit` is append-only (0018 triggers), so its column is added and
dropped with a plain ALTER TABLE, never a batch copy: a SQLite batch would
rebuild the table and lose the triggers. Adding a column with a default
updates no row, so the triggers do not fire. The upgrade and downgrade are
tested on SQLite only; Postgres is the named SCU 05 CI gap.

Revision ID: 0019_egress_channels
Revises: 0018_live_fetch_budget
Create Date: 2026-12-21 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# The research default is an open owner question kept in one place until it is
# answered; this file is unmerged, so reading it here does not rewrite history.
from db.models import RESEARCH_FETCH_DEFAULT

revision: str = "0019_egress_channels"
down_revision: str | None = "0018_live_fetch_budget"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("organizations") as batch:
        batch.add_column(
            sa.Column(
                "research_fetch_enabled",
                sa.Boolean(),
                nullable=False,
                server_default=sa.true() if RESEARCH_FETCH_DEFAULT else sa.false(),
            )
        )
        batch.add_column(
            sa.Column(
                "market_prices_fetch_enabled",
                sa.Boolean(),
                nullable=False,
                server_default=sa.true(),
            )
        )
    with op.batch_alter_table("live_fetch_settings") as batch:
        batch.add_column(
            sa.Column(
                "research_suspended",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
        batch.add_column(
            sa.Column(
                "market_prices_suspended",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
    op.add_column(
        "live_fetch_audit",
        sa.Column(
            "channel",
            sa.String(16),
            nullable=False,
            server_default=sa.text("'live_lookup'"),
        ),
    )


def downgrade() -> None:
    op.drop_column("live_fetch_audit", "channel")
    with op.batch_alter_table("live_fetch_settings") as batch:
        batch.drop_column("market_prices_suspended")
        batch.drop_column("research_suspended")
    with op.batch_alter_table("organizations") as batch:
        batch.drop_column("market_prices_fetch_enabled")
        batch.drop_column("research_fetch_enabled")
