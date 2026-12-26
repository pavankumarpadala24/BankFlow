#!/bin/sh
set -eu
: "${PGDATA:=/var/lib/postgresql/data}"
umask 077
mkdir -p "$PGDATA"
chown postgres:postgres "$PGDATA"
chmod 700 "$PGDATA"
passfile=/tmp/bankflow-repl.pgpass
printf 'db:5432:*:bankflow_repl:%s\n' "$(cat /run/secrets/repl_password)" > "$passfile"
chown postgres:postgres "$passfile"
chmod 600 "$passfile"
if [ ! -s "$PGDATA/PG_VERSION" ]; then
  if [ -n "$(ls -A "$PGDATA")" ]; then
    echo "Standby directory not empty; refusing automatic replacement." >&2
    exit 1
  fi
  su-exec postgres pg_basebackup --pgdata="$PGDATA" --write-recovery-conf \
    --checkpoint=fast --wal-method=stream --slot=bankflow_standby \
    --dbname="host=db port=5432 user=bankflow_repl application_name=bankflow_secure_standby passfile=$passfile sslmode=verify-full sslrootcert=/run/secrets/ca.crt"
fi
test -f "$PGDATA/standby.signal"
# Standby is inspected through its local socket; no TCP clients are served.
exec docker-entrypoint.sh postgres -c hot_standby=on -c listen_addresses=''
