#!/bin/sh
set -eu
umask 077
pgpass=$(mktemp)
trap 'rm -f "$pgpass"' EXIT
printf 'db:5432:bankflow:bankflow:%s\n' "$(cat /run/secrets/db_password)" > "$pgpass"
PGPASSFILE="$pgpass" psql 'host=db dbname=bankflow user=bankflow sslmode=verify-full sslrootcert=/run/secrets/ca.crt' \
  -X -v ON_ERROR_STOP=1 --single-transaction -f /schema.sql
