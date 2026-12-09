"""add organisation invoice settings (bank details, terms, brand colour)

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-09 23:30:00

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, None] = "c3d4e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("organisations", sa.Column("bank_name", sa.String(length=100), nullable=True))
    op.add_column("organisations", sa.Column("bank_account_name", sa.String(length=255), nullable=True))
    op.add_column("organisations", sa.Column("bank_account_number", sa.String(length=20), nullable=True))
    op.add_column("organisations", sa.Column("invoice_terms", sa.Text(), nullable=True))
    op.add_column("organisations", sa.Column("brand_color", sa.String(length=7), nullable=True))


def downgrade() -> None:
    op.drop_column("organisations", "brand_color")
    op.drop_column("organisations", "invoice_terms")
    op.drop_column("organisations", "bank_account_number")
    op.drop_column("organisations", "bank_account_name")
    op.drop_column("organisations", "bank_name")
