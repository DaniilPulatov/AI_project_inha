#!/bin/sh
# Runs once when the Postgres volume is created. Creates the read-only role used by
# external read-only tools (e.g. Grafana); alembic revision 0002 grants it SELECT on all tables.
set -e
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<SQL
DO \$\$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'monitor_ro') THEN
    CREATE ROLE monitor_ro LOGIN;
  END IF;
END \$\$;
ALTER ROLE monitor_ro PASSWORD '${MONITOR_RO_PASSWORD}';
SQL
