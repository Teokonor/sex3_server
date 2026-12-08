"""user rating

Revision ID: 0002_rating
Revises: 0001_auth
Create Date: 2026-12-08
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_rating"
down_revision: Union[str, None] = "0001_auth"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("rating", sa.Integer(), nullable=False, server_default="1200"),
    )


def downgrade() -> None:
    op.drop_column("users", "rating")
