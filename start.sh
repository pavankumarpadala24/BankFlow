#!/usr/bin/env bash
# Run from any directory. Requires Bash, Docker Compose v2, openssl and curl.
set -euo pipefail
cd "$(dirname "$0")"
umask 077
mode="${1:-}"
case "$mode" in
  ""|--copy|--fresh) ;;
  *) echo "Usage: bash start.sh [--copy|--fresh]"; exit 2 ;;
esac
if [[ ! -e .env ]]; then
  m=$(openssl rand -hex 10)
  r=$(openssl rand -hex 10)
  printf 'MAKER_PASSWORD=%s\nCHECKER_PASSWORD=%s\n' "$m" "$r" > .env
fi
function phase_four() { docker compose -p bankflow4 "$@"; }
phase_four up -d --wait db
function target_sql() {
  phase_four exec -T db psql -X -v ON_ERROR_STOP=1 -U bankflow -d bankflow "$@"
}
existing=$(target_sql -Atc "SELECT to_regclass('public.transfers') IS NOT NULL")
if [[ "$existing" == "f" && "$mode" == "--copy" ]]; then
  echo "Reading your running Phase 3 demo. No changes will be made to its database."
  source_id=$(docker ps -q --filter label=com.docker.compose.project=bankflow3 --filter label=com.docker.compose.service=db)
  if [[ -z "$source_id" || "$source_id" == *$'\n'* ]]; then
    echo "Expected one running BankFlow database. Start the original project on port 8082 and retry."
    exit 1
  fi
  snapshot=$(mktemp ./phase3.XXXXXXXX)
  trap 'rm -f "$snapshot"' EXIT
  docker exec "$source_id" pg_dump -U bankflow -d bankflow --no-owner --no-privileges \
    --table=public.accounts --table=public.transfers --table=public.events > "$snapshot"
  test -s "$snapshot"
  target_sql --single-transaction -f - < "$snapshot"
  # Explicitly synchronize the identity sequence even if a selective dump omitted setval.
  target_sql -c "SELECT setval(pg_get_serial_sequence('events','seq'), COALESCE(MAX(seq),1), COUNT(*)>0) FROM events"
  target_sql -c 'SELECT count(*) AS imported_transfers FROM transfers'
elif [[ "$existing" == "t" ]]; then
  echo "Reusing Phase 4 data. No additional import."
elif [[ "$mode" != "--fresh" || "$existing" != "f" ]]; then
  echo "First run: use bash start.sh --copy to copy Phase 3, or bash start.sh --fresh for seed data."
  exit 1
fi
phase_four up -d --build
for attempt in {1..75}; do
  code=$(curl --max-time 3 -so /dev/null -w '%{http_code}' http://127.0.0.1:8083/api/snapshot || true)
  if [[ "$code" == 401 ]] && curl --max-time 3 -fsS http://127.0.0.1:8083/ > /dev/null; then
    echo "BankFlow login is ready at http://localhost:8083"
    echo "Local passwords are in .env. Use maya (MAKER_PASSWORD) or ravi (CHECKER_PASSWORD)."
    echo "On macOS run: open -e .env"
    exit 0
  fi
  sleep 2
done
echo "API not ready. See docker compose -p bankflow4 logs --tail 80 api ui"
exit 1
