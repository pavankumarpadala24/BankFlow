#!/bin/sh
set -eu
# PostgreSQL demands a restricted key owned by its service UID.
mkdir -p /run/bankflow-tls
cp /run/secrets/db.crt /run/bankflow-tls/server.crt
cp /run/secrets/db.key /run/bankflow-tls/server.key
chown -R postgres:postgres /run/bankflow-tls
chmod 700 /run/bankflow-tls
chmod 600 /run/bankflow-tls/server.key
exec docker-entrypoint.sh postgres -c ssl=on \
  -c ssl_cert_file=/run/bankflow-tls/server.crt -c ssl_key_file=/run/bankflow-tls/server.key \
  -c hba_file=/etc/bankflow-pg_hba.conf -c wal_level=replica \
  -c max_wal_senders=5 -c max_replication_slots=5 -c max_slot_wal_keep_size=256MB
