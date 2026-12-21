#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if ! docker network inspect bankflow3_default >/dev/null 2>&1; then
  echo "Start your existing BankFlow-Phase3 application first. See README.md."
  exit 1
fi
if [[ "$(curl -so /dev/null --max-time 5 -w '%{http_code}' http://127.0.0.1:8082/api/snapshot || true)" != 401 ]]; then
  echo "The existing Phase 3 login service is not ready on port 8082. Check Phase 3, then retry."
  exit 1
fi
docker compose -p bankflow4ui -f ui-only.yaml up -d --build --force-recreate web
for attempt in {1..25}; do
  status=$(curl --max-time 3 -so /dev/null -w '%{http_code}' http://127.0.0.1:8083/api/snapshot || true)
  if [[ "$status" == "401" ]] && curl --max-time 3 -fsS http://127.0.0.1:8083/ >/dev/null; then
    echo 'Ready at http://localhost:8083 — use the same Phase 3 logins. Actions affect the same sandbox ledger.'
    exit 0
  fi
  sleep 1
done
echo "Check docker compose -p bankflow4ui -f ui-only.yaml logs --tail 60 web"
exit 1
