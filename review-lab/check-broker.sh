#!/usr/bin/env bash
# Disposable local test. All volume cleanup is limited to a fresh random project.
set -euo pipefail
cd "$(dirname "$0")"
project="review-check-$(python3 -c 'import secrets; print(secrets.token_hex(8))')"
LAB_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
export LAB_PASSWORD
compose() { docker compose -f compose.yaml -p "$project" "$@"; }
cleanup() {
    status=$?
    trap - EXIT
    if (( status != 0 )); then compose logs --tail 60 worker || true; fi
    compose --profile tools down --volumes || exit 1
    exit "$status"
}
docker compose version
trap cleanup EXIT
compose build worker
compose run --rm -T smoke
compose up -d worker
compose run --rm -T send
check_rows() {
    compose exec -T worker python - <<'PY'
from contextlib import closing
import sqlite3
import time
import sys

for _ in range(40):
    try:
        with closing(sqlite3.connect("file:/data/review.db?mode=ro", uri=True)) as db:
            rows = db.execute("SELECT result FROM cases ORDER BY id").fetchall()
        if len(rows) == 6:
            for row in rows:
                print(row[0])
            sys.exit(0)
    except sqlite3.OperationalError:
        pass
    time.sleep(0.5)
sys.exit("Expected six persisted cases")
PY
}
check_rows | diff -u example-results.jsonl -
compose restart worker
check_rows | diff -u example-results.jsonl -
echo 'Verified the six decisions before and after worker restart.'
