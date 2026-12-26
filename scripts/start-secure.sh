#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
bash scripts/prepare-secure.sh
lab=(docker compose -f compose.secure.yml -p bankflow-secure)
"${lab[@]}" up -d --build
for attempt in {1..90}; do
  code=$(curl --cacert .bankflow-secure/ca.crt --max-time 3 -so /dev/null -w '%{http_code}' https://127.0.0.1:8443/api/snapshot || true)
  if [[ "$code" == 401 ]] && curl --cacert .bankflow-secure/ca.crt -fsS https://127.0.0.1:8443/ >/dev/null; then
    echo "Isolated HTTPS sandbox: https://127.0.0.1:8443 (CA: .bankflow-secure/ca.crt)"
    exit 0
  fi
  sleep 2
done
echo "Secure lab failed to become ready; inspect Compose logs." >&2
exit 1
