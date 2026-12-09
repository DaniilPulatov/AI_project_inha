"""server default now() for sales_daily.ingested_at (bulk COPY bypasses the ORM)

Revision ID: 0003
Revises: 0002
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("sales_daily") as b:
        b.alter_column("ingested_at", server_default=sa.func.now(), existing_type=sa.DateTime(timezone=True), existing_nullable=False)


def downgrade() -> None:
    with op.batch_alter_table("sales_daily") as b:
        b.alter_column("ingested_at", server_default=None, existing_type=sa.DateTime(timezone=True), existing_nullable=False)
