#!/bin/sh
# PostgreSQL's image runs init scripts only on a new primary volume.
set -eu
: "${REPLICATION_PASSWORD:?Missing replication password}"
psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
    --set=repl_password="$REPLICATION_PASSWORD" <<'SQL'
CREATE ROLE bankflow_repl WITH LOGIN REPLICATION PASSWORD :'repl_password';
SELECT pg_create_physical_replication_slot('bankflow_standby');
SQL
# Replication connections are confined to the private Compose network.
printf '\nhost replication bankflow_repl all scram-sha-256\n' >> "$PGDATA/pg_hba.conf"
