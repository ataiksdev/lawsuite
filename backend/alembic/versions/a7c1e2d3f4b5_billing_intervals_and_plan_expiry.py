"""billing intervals, period end and plan expiry

Revision ID: a7c1e2d3f4b5
Revises: 6337396c7131
Create Date: 2026-12-06 16:30:00

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a7c1e2d3f4b5"
down_revision: str | None = "6337396c7131"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("organisations", sa.Column("billing_interval", sa.String(length=20), nullable=True))
    op.add_column("organisations", sa.Column("current_period_end", sa.DateTime(timezone=True), nullable=True))
    op.add_column("organisations", sa.Column("plan_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("organisations", sa.Column("plan_expiry_reason", sa.String(length=30), nullable=True))
    op.add_column("billing_transactions", sa.Column("billing_interval", sa.String(length=20), nullable=True))


def downgrade() -> None:
    op.drop_column("billing_transactions", "billing_interval")
    op.drop_column("organisations", "plan_expiry_reason")
    op.drop_column("organisations", "plan_expires_at")
    op.drop_column("organisations", "current_period_end")
    op.drop_column("organisations", "billing_interval")
