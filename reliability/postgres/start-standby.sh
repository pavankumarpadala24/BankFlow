#!/bin/sh
set -eu
: "${REPLICATION_PASSWORD:?Missing replication password}"
: "${PGDATA:=/var/lib/postgresql/data}"
umask 077
mkdir -p "$PGDATA"
chown postgres:postgres "$PGDATA"
chmod 700 "$PGDATA"
# Keep the password outside PGDATA (basebackup needs an empty destination).
passfile=/tmp/bankflow-repl.pgpass
printf 'db:5432:*:bankflow_repl:%s\n' "$REPLICATION_PASSWORD" > "$passfile"
chown postgres:postgres "$passfile"
chmod 600 "$passfile"
if [ ! -s "$PGDATA/PG_VERSION" ]; then
    # Refuse to overwrite a partial or unknown cluster. Rebuild intentionally.
    if [ -n "$(ls -A "$PGDATA")" ]; then
        echo "Standby data directory is not empty; inspect it before rebuilding." >&2
        exit 1
    fi
    su-exec postgres pg_basebackup --pgdata="$PGDATA" --write-recovery-conf \
        --checkpoint=fast --wal-method=stream --slot=bankflow_standby \
        --dbname="host=db port=5432 user=bankflow_repl application_name=bankflow_standby passfile=$passfile"
fi
if [ ! -f "$PGDATA/standby.signal" ]; then
    echo "Expected a recovery-only standby; refusing to boot a promoted or unknown cluster." >&2
    exit 1
fi
exec docker-entrypoint.sh postgres -c hot_standby=on
