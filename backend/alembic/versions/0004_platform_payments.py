"""bots.platform/bot_token/phase/published_at + payments table

Revision ID: 0004_platform_payments
Revises: 0003_bot_variables
Create Date: 2026-10-20

Bots gain a delivery platform (`telegram` | `bale`, NULL until the user connects one), the token
that platform issued, and the two-state publishing lifecycle: `phase` is `dev` until the bot is
published, which requires one verified payment, and `published_at` records when it happened.

The payments table stores Zarinpal orders per bot publish: a pending row is created when the user
starts checkout, carries the gateway `authority` once the redirect URL exists, and is settled to
`paid`/`failed` by verification. One bot publish needs exactly one paid payment, enforced by the
service — unpaid bots cannot start a production build.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004_platform_payments"
down_revision = "0003_bot_variables"
branch_labels = None
depends_on = None

JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.add_column("bots", sa.Column("platform", sa.String(16), nullable=True))
    op.add_column("bots", sa.Column("bot_token", sa.Text, nullable=True))
    op.add_column(
        "bots",
        sa.Column("phase", sa.String(16), nullable=False, server_default=sa.text("'dev'")),
    )
    op.add_column("bots", sa.Column("published_at", sa.DateTime(timezone=True), nullable=True))

    op.create_table(
        "payments",
        sa.Column("id", postgresql.VARCHAR(64), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(64),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("bot_id", sa.String(64), nullable=False),
        sa.Column("amount", sa.Integer, nullable=False),
        sa.Column("status", sa.String(16), nullable=False, default="pending"),
        sa.Column("authority", sa.String(64), nullable=True),
        sa.Column("ref_id", sa.String(64), nullable=True),
        sa.Column("failure", JSONB, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_payments_workspace_created", "payments", ["workspace_id", "created_at"])
    op.create_index("ix_payments_bot", "payments", ["bot_id"])
    op.create_index("ix_payments_authority", "payments", ["authority"], postgresql_where=sa.text("authority IS NOT NULL"))


def downgrade() -> None:
    op.drop_index("ix_payments_authority", table_name="payments")
    op.drop_index("ix_payments_bot", table_name="payments")
    op.drop_index("ix_payments_workspace_created", table_name="payments")
    op.drop_table("payments")
    op.drop_column("bots", "published_at")
    op.drop_column("bots", "phase")
    op.drop_column("bots", "bot_token")
    op.drop_column("bots", "platform")
