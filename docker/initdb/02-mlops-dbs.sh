#!/bin/sh
# Runs once when the Postgres volume is created: own databases for MLflow and Prefect on the same server.
set -e
for db in mlflow prefect; do
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -c "CREATE DATABASE $db OWNER \"$POSTGRES_USER\""
done
