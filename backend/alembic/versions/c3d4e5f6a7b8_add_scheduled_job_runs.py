"""add scheduled_job_runs

Revision ID: c3d4e5f6a7b8
Revises: ec1790b1fb97
Create Date: 2026-12-09 01:30:00

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c3d4e5f6a7b8"
down_revision: Union[str, None] = "ec1790b1fb97"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "scheduled_job_runs",
        sa.Column("job", sa.String(length=100), nullable=False),
        sa.Column("period", sa.String(length=20), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("job", "period"),
    )
    # The app connects as a least-privilege role (scripts/setup_*_rls_role.sql).
    # Default privileges normally cover new tables, but only for tables created
    # by the role they were set for, so grant explicitly to whichever exists.
    op.execute(
        """
        DO $$
        DECLARE r text;
        BEGIN
            FOREACH r IN ARRAY ARRAY['legalops', 'legalops_app'] LOOP
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
                    EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON scheduled_job_runs TO %I', r);
                END IF;
            END LOOP;
        END $$;
        """
    )


def downgrade() -> None:
    op.drop_table("scheduled_job_runs")
