#!/usr/bin/env bash
# A separate kind cluster only. Never use this script against an existing Helm/cloud context.
set -euo pipefail
cd "$(dirname "$0")/.."
cluster=bankflow-gitops
context=kind-bankflow-gitops
umask 077
export KUBECONFIG="$PWD/.bankflow-gitops-kubeconfig"
revision=$(git rev-parse HEAD)
[[ "$revision" =~ ^[0-9a-f]{40}$ ]] || { echo "Expected checked-out Git commit" >&2; exit 2; }
short=${revision:0:12}
[[ -z "$(git status --porcelain -- backend frontend deploy)" ]] || { echo "Commit or stash application/deployment changes before building pinned GitOps images." >&2; exit 2; }
for tool in docker kind kubectl git python3; do
  command -v "$tool" >/dev/null || { echo "Missing command: $tool" >&2; exit 2; }
done
docker info >/dev/null
if ! kind get clusters | grep -Fxq "$cluster"; then
  kind create cluster --name "$cluster" --kubeconfig "$KUBECONFIG" --image kindest/node:v1.32.2 --wait 120s
else
  kind export kubeconfig --name "$cluster" --kubeconfig "$KUBECONFIG"
fi
chmod 600 "$KUBECONFIG"
k=(kubectl --context "$context")
# The context must be this local kind cluster, never a remote cluster.
server=$("${k[@]}" config view --minify -o jsonpath='{.clusters[0].cluster.server}')
[[ "$server" =~ ^https://(127\.0\.0\.1|localhost):[0-9]+$ ]] || { echo "Refusing non-local Kubernetes API: $server" >&2; exit 2; }
"${k[@]}" get --raw /readyz >/dev/null
for ns in bankflow-lab bankflow-observability argocd; do
  "${k[@]}" create namespace "$ns" --dry-run=client -o yaml | "${k[@]}" apply -f -
done
if [[ -n "$("${k[@]}" -n bankflow-lab get secrets -l owner=helm,name=bankflow -o name)" ]]; then
  echo "Refusing to take ownership from an existing Helm release." >&2
  exit 2
fi
# No secrets in Git, application spec or Argo CD; create them separately.
BANKFLOW_KUBE_PRIVATE_DIR=.bankflow-gitops bash scripts/prepare-kubernetes.sh "$context"
docker build -f backend/Dockerfile.otel -t "bankflow-api:gitops-$short" backend
docker build -t "bankflow-ui:gitops-$short" frontend
kind load docker-image --name "$cluster" "bankflow-api:gitops-$short" "bankflow-ui:gitops-$short"
# Official pinned manifest, on this disposable cluster only.
"${k[@]}" -n argocd apply --server-side --force-conflicts -f https://raw.githubusercontent.com/argoproj/argo-cd/v3.2.12/manifests/install.yaml
"${k[@]}" wait --for=condition=Established crd/applications.argoproj.io crd/appprojects.argoproj.io --timeout=90s
"${k[@]}" -n argocd rollout status deploy/argocd-repo-server --timeout=240s
"${k[@]}" -n argocd rollout status statefulset/argocd-application-controller --timeout=240s
"${k[@]}" apply -f deploy/gitops/project.yaml
sed -e "s/REPLACE_GIT_REVISION/$revision/g" -e "s/REPLACE_SHORT_REVISION/$short/g" deploy/gitops/applications.yaml | "${k[@]}" apply -f -
echo "Argo CD now reconciles both Applications at Git commit $revision"
echo "Run: python3 scripts/gitops-tracing-check.py"
