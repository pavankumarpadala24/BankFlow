#!/usr/bin/env bash
# Install resource metrics only in the dedicated local kind lab.
set -euo pipefail
cd "$(dirname "$0")/.."
context=${1:?Usage: bash scripts/prepare-hpa.sh kind-bankflow-lab}
[[ "$context" == "kind-bankflow-lab" ]] || { echo "Refusing to install test-only insecure kubelet TLS flags outside kind-bankflow-lab." >&2; exit 2; }
kind get clusters | grep -qx bankflow-lab
k=(kubectl --context "$context")
"${k[@]}" get nodes
"${k[@]}" apply -f https://github.com/kubernetes-sigs/metrics-server/releases/download/v0.7.2/components.yaml
# kind uses self-signed kubelet serving certs. Test-only exception for the
# metrics scraper, NOT for BankFlow HTTPS; never apply it to OCI/production.
if ! "${k[@]}" -n kube-system get deploy metrics-server -o jsonpath='{.spec.template.spec.containers[0].args}' | grep -q -- '--kubelet-insecure-tls'; then
  "${k[@]}" -n kube-system patch deployment metrics-server --type=json \
    -p='[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'
fi
"${k[@]}" -n kube-system rollout status deploy/metrics-server --timeout=180s
"${k[@]}" wait --for=condition=Available apiservice/v1beta1.metrics.k8s.io --timeout=180s
echo "Metrics Server ready in dedicated kind lab."
