"""views for monitoring and the read-only role monitor_ro

Revision ID: 0002
Revises: 0001
"""
from collections.abc import Sequence

from alembic import op
from app.db.repo import VIEWS_SQL

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The role is created WITHOUT a password: the DB admin sets it once with
#   ALTER ROLE monitor_ro PASSWORD '...';
# (docker/initdb/01-roles.sh does this from MONITOR_RO_PASSWORD), so no secret lives in git.
ROLE_SQL = """
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'monitor_ro') THEN
    CREATE ROLE monitor_ro LOGIN;
  END IF;
END $$;
GRANT USAGE ON SCHEMA public TO monitor_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO monitor_ro;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO monitor_ro;
"""


def upgrade() -> None:
    op.execute(VIEWS_SQL)
    if op.get_bind().dialect.name == "postgresql":
        op.execute(ROLE_SQL)


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM monitor_ro")
        op.execute("ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE SELECT ON TABLES FROM monitor_ro")
        op.execute("REVOKE USAGE ON SCHEMA public FROM monitor_ro")
    op.execute("DROP VIEW IF EXISTS prediction_vs_actual")
