#!/usr/bin/env bash
# No Phase 4 database is imported, mounted or modified.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
if [[ ! -e .env.reliability ]]; then
  printf 'MAKER_PASSWORD=%s\nCHECKER_PASSWORD=%s\nBANKFLOW_JWT_SECRET=%s\nBANKFLOW_DB_PASSWORD=%s\nREPLICATION_PASSWORD=%s\n' \
    "$(openssl rand -hex 12)" "$(openssl rand -hex 12)" "$(openssl rand -base64 32)" \
    "$(openssl rand -hex 24)" "$(openssl rand -hex 24)" > .env.reliability
fi
lab=(docker compose --env-file .env.reliability -f compose.reliability.yml -p bankflow-reliability)
"${lab[@]}" up -d --build
# Probe both API replicas with one token in the test harness; here only check
# that the local web app and proxy are listening.
for attempt in {1..90}; do
  code=$(curl --max-time 3 -so /dev/null -w '%{http_code}' http://127.0.0.1:8084/api/snapshot || true)
  if [[ "$code" == 401 ]] && curl --max-time 3 -fsS http://127.0.0.1:8084/ >/dev/null &&
      curl --max-time 3 -fsS http://127.0.0.1:8475/proxies/postgres >/dev/null; then
    echo "Isolated reliability lab: http://127.0.0.1:8084"
    echo "Local credentials are in .env.reliability (never commit them)."
    exit 0
  fi
  sleep 2
done
echo "Lab not ready; inspect the reliability Compose logs." >&2
exit 1
