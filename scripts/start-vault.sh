#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
bash scripts/prepare-vault.sh
lab=(docker compose -f compose.vault.yml -p bankflow-vault)
"${lab[@]}" up -d vault
python3 scripts/vault-lab.py bootstrap
"${lab[@]}" run --rm --no-deps -T api-agent
"${lab[@]}" run --rm --no-deps -T db-agent
"${lab[@]}" up -d --build db api-a api-b ui
for attempt in {1..90}; do
  code=$(curl --cacert .bankflow-vault/ca.crt --max-time 3 -so /dev/null -w '%{http_code}' https://127.0.0.1:8445/api/snapshot || true)
  if [[ "$code" == 401 ]] && curl --cacert .bankflow-vault/ca.crt -fsS https://127.0.0.1:8445/ >/dev/null; then
    echo "Isolated Vault-backed BankFlow: https://127.0.0.1:8445 (CA: .bankflow-vault/ca.crt)"
    exit 0
  fi
  sleep 2
done
echo "Vault-backed lab failed to become ready; inspect Compose logs." >&2
exit 1
