#!/bin/bash
# Nightly dump of all databases (app, MLflow, Prefect); keeps 7 days. Run by demandops-backup.timer.
set -euo pipefail
cd /opt/demandops
mkdir -p /var/backups/demandops
out=/var/backups/demandops/$(date +%F).sql.gz
docker compose exec -T db sh -c 'pg_dumpall -U "$POSTGRES_USER"' | gzip > "$out.tmp" && mv "$out.tmp" "$out"
find /var/backups/demandops -name '*.sql.gz' -mtime +7 -delete
