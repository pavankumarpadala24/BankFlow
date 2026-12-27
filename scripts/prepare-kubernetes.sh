#!/usr/bin/env bash
# Separate generated credentials for the Kubernetes lab; no cloud provisioning.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
context=${1:?Usage: bash scripts/prepare-kubernetes.sh EXPLICIT_KUBE_CONTEXT}
namespace=bankflow-lab
k=(kubectl --context "$context")
"${k[@]}" get --raw /readyz >/dev/null
dir=${BANKFLOW_KUBE_PRIVATE_DIR:-.bankflow-kube}
case "$dir" in .bankflow-kube|.bankflow-gitops) ;; *) echo "Unexpected private directory" >&2; exit 2;; esac
if [[ ! -d "$dir" ]]; then
  work=$(mktemp -d "${dir}.tmp.XXXXXXXX")
  trap 'rm -rf "$work"' EXIT
  mkdir "$work/scripts"
  cp scripts/prepare-secure.sh "$work/scripts/"
  bash "$work/scripts/prepare-secure.sh"
  mv "$work/.bankflow-secure" "$dir"
fi
# Validate locally before sending certificates; never disable verification.
openssl verify -CAfile "$dir/ca.crt" "$dir/web.crt" >/dev/null
if ! "${k[@]}" get namespace "$namespace" >/dev/null 2>&1; then
  "${k[@]}" create namespace "$namespace"
fi
# Create once. Never silently change passwords on an existing PVC.
if ! "${k[@]}" -n "$namespace" get secret bankflow-lab-credentials >/dev/null 2>&1; then
  "${k[@]}" -n "$namespace" create secret generic bankflow-lab-credentials \
    --from-file=MAKER_PASSWORD="$dir/maker" \
    --from-file=CHECKER_PASSWORD="$dir/checker" \
    --from-file=BANKFLOW_JWT_SECRET="$dir/jwt" \
    --from-file=spring.datasource.password="$dir/db_password"
fi
if ! "${k[@]}" -n "$namespace" get secret bankflow-lab-tls >/dev/null 2>&1; then
  "${k[@]}" -n "$namespace" create secret tls bankflow-lab-tls \
    --cert="$dir/web.crt" --key="$dir/web.key"
fi
# Fail if an existing secret belongs to a different local lab; no secret output.
"${k[@]}" -n "$namespace" get secret bankflow-lab-credentials bankflow-lab-tls -o json | python3 -c '
import base64, json, pathlib, sys
root = pathlib.Path(sys.argv[1])
expected = {"bankflow-lab-credentials":{"MAKER_PASSWORD":"maker","CHECKER_PASSWORD":"checker","BANKFLOW_JWT_SECRET":"jwt","spring.datasource.password":"db_password"}, "bankflow-lab-tls":{"tls.crt":"web.crt","tls.key":"web.key"}}
for item in json.load(sys.stdin)["items"]:
    for key, name in expected[item["metadata"]["name"]].items():
        if base64.b64decode(item["data"][key]) != (root / name).read_bytes():
            sys.exit("Existing Kubernetes secret does not match private lab files. Stop; inspect before intentional rotation.")
print("PASS: TLS and application secret mounts prepared without printing credentials.")
' "$dir"
