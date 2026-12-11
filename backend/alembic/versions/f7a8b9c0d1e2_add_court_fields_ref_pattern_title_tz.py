"""add matter court fields, org matter_ref_pattern and timezone, user title

Revision ID: f7a8b9c0d1e2
Revises: e6f7a8b9c0d1
Create Date: 2026-12-11 17:00:00

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f7a8b9c0d1e2"
down_revision: Union[str, None] = "e6f7a8b9c0d1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_MATTER_COLUMNS = (
    ("suit_no", 100),
    ("court", 255),
    ("court_division", 255),
    ("judge", 255),
    ("opposing_party", 255),
    ("opposing_counsel", 255),
)


def upgrade() -> None:
    for name, length in _MATTER_COLUMNS:
        op.add_column("matters", sa.Column(name, sa.String(length=length), nullable=True))
    op.create_index("ix_matters_suit_no", "matters", ["suit_no"])

    op.add_column("organisations", sa.Column("matter_ref_pattern", sa.String(length=50), nullable=True))
    op.add_column("organisations", sa.Column("timezone", sa.String(length=64), nullable=True))

    op.add_column("users", sa.Column("title", sa.String(length=30), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "title")
    op.drop_column("organisations", "timezone")
    op.drop_column("organisations", "matter_ref_pattern")
    op.drop_index("ix_matters_suit_no", table_name="matters")
    for name, _ in reversed(_MATTER_COLUMNS):
        op.drop_column("matters", name)
