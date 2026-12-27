#!/bin/sh
set -eu
# The replica is distinct from the application's database credential.
password=$(cat /run/secrets/repl_password)
psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
  --set=repl_password="$password" <<'SQL'
CREATE ROLE bankflow_repl WITH LOGIN REPLICATION PASSWORD :'repl_password';
SELECT pg_create_physical_replication_slot('bankflow_standby');
SQL
