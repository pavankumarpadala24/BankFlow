# BankFlow Helm and Kubernetes reliability lab

This optional chart leaves the base Compose, reliability Compose and secure
Compose labs unchanged. It deploys two Spring Boot API replicas (a ClusterIP
Service, preferred host anti-affinity, rolling updates, a PodDisruptionBudget
and separate startup/liveness/database readiness probes), one Nginx HTTPS UI,
and one PostgreSQL StatefulSet with a persistent volume claim. Nginx proxies
to the API Service, and all application Services remain internal. The API
replicas share a mounted private JWT key; no application passwords are in
Helm values or rendered manifests. Secrets are created independently.

This is a disposable **synthetic ledger**, not a production banking workload.
HTTPS is verified from the client; UI-to-API HTTP and API-to-PostgreSQL TCP
are not encrypted in this chart. The separate secure Compose lab verifies
encrypted database and WAL transport. Kubernetes Secrets are not a managed
vault and require cluster RBAC and encryption-at-rest configuration. The
database and UI each have a single replica. A PDB only protects against some
voluntary disruptions, not node/zone failures. The network policies restrict
database ingress to API pods and API ingress to UI pods only when the CNI
supports NetworkPolicy; the default kind networking is not an enforcement test.
The chart initializes schema on creation of a **new** database volume; future
schema changes need an explicit reviewed migration. Chart and backend schema
copies must match (checked in CI).

## Local Mac / Linux installation

Requirements: Docker Desktop or Engine, kind, kubectl, Helm 3, OpenSSL,
Python 3.9+, Bash. Use a dedicated local Kubernetes context. On macOS install:

```bash
brew install kind kubernetes-cli helm
```

Run from BankFlow repo root (keep existing local uncommitted changes safe):

```bash
kind create cluster --name bankflow-lab
kubectl --context kind-bankflow-lab get nodes
docker build -t bankflow-api:lab backend
docker build -t bankflow-ui:lab frontend
kind load docker-image --name bankflow-lab bankflow-api:lab bankflow-ui:lab
bash scripts/prepare-kubernetes.sh kind-bankflow-lab
helm lint --strict deploy/helm/bankflow
helm --kube-context kind-bankflow-lab -n bankflow-lab upgrade --install bankflow \
  deploy/helm/bankflow --wait --timeout 6m
kubectl --context kind-bankflow-lab -n bankflow-lab get pods,pvc
```

If your Mac has limited RAM, stop other lab containers temporarily (do not
delete volumes). A single kind node can run both API replicas; this proves
process/pod resilience, not independent node resilience.

Open a new terminal to access the lab:

```bash
kubectl --context kind-bankflow-lab -n bankflow-lab port-forward \
  --address 127.0.0.1 svc/bankflow-ui 18443:443
```

Use https://127.0.0.1:18443; trust the local public CA only for this lab
(`.bankflow-kube/ca.crt`). The credentials and certificates in
`.bankflow-kube/` are separate from existing Compose secrets and ignored by
Git. Never disable certificate verification or share this directory. Reuse
existing matching secrets on repeated deployments; conflicting secret values
are rejected rather than overwritten. Kubernetes HTTPS probes test the
listener, and the Python checker independently verifies the chain/hostname
with strict X.509 flags. The generated lab certificates expire; for renewal,
stop the UI, reissue the leaf under the existing CA with the certificate
generator in a staging copy, deliberately update the TLS secret, restart UI
and verify. Never change the database password independently of the ledger.

Stop the manual port-forward before running the smoke script; it creates its
own dedicated forward. It checks HTTPS, unauthenticated rejection and
authenticated reads served by all ready replicas.

```bash
python3 scripts/kubernetes-smoke.py --context kind-bankflow-lab
# Optional synthetic disruptive drill: API rolling restart and DB pod restart
python3 scripts/kubernetes-smoke.py --context kind-bankflow-lab --drill
```

The drill submits a new PENDING synthetic transfer (no money is moved),
measures real reads and failures throughout the API rolling restart, then
recreates the PostgreSQL pod and verifies that the same PVC and transfer
persist. A deliberate database restart can interrupt reads; this is not DB
failover. Results are in ignored `test-results/kubernetes/smoke.json`.
CI also tests a Helm scale-up from two to three API replicas and rollback
to two, and uploads actual evidence.

## Optional CPU-based Horizontal Pod Autoscaler

The existing two-replica deployment remains the default. With autoscaling
enabled, Helm omits the Deployment replica count so it does not overwrite the
HPA controller's desired scale. The chart provides a bounded CPU-based
`autoscaling/v2` HPA, two-replica minimum, configurable maximum (default four)
and a deliberate scale-down stabilization window.

In the dedicated local kind cluster only, install pinned Metrics Server and
its **test-only** `--kubelet-insecure-tls` flag for kind's self-signed kubelet
certificates. The script refuses other context names. This exception affects
metrics collection only; BankFlow still uses strict HTTPS verification.
Do not use this setup on OKE or production. There use the platform's
authenticated metrics API and verified kubelet TLS.

After updating the repo, ensure the existing Helm release is healthy and run:

```bash
bash scripts/prepare-hpa.sh kind-bankflow-lab
helm --kube-context kind-bankflow-lab -n bankflow-lab upgrade bankflow \
  deploy/helm/bankflow --reuse-values --wait --timeout 5m \
  --set autoscaling.enabled=true --set autoscaling.minReplicas=2 --set autoscaling.maxReplicas=4 \
  --set autoscaling.targetCPUUtilizationPercentage=25 \
  --set autoscaling.scaleDownStabilizationSeconds=30
kubectl --context kind-bankflow-lab -n bankflow-lab get hpa
python3 scripts/kubernetes-hpa-check.py --context kind-bankflow-lab
```

The lower 25% CPU target and shorter 30-second scale-down window are
controlled demonstration settings (not production sizing). The smoke test
uses bounded concurrent authenticated snapshot reads over verified HTTPS,
observes real HPA CPU metrics and an increased number of ready pods, stops
traffic, verifies automatic return to minimum replicas, and records actual
read successes/failures and scale timings in `test-results/kubernetes/hpa.json`.
No manual replica adjustment, synthetic metric or stress process is used in
the HPA drill. HPA scales API pods, not the single database or UI; a one-node
kind cluster demonstrates controller behavior, not independent-node capacity.
Do not run in parallel with other load tests. If HPA does not scale up,
inspect `kubectl top pods` and `kubectl describe hpa bankflow-api` rather than
claiming a pass. Run the earlier rolling-restart drill with HPA disabled.

Disable HPA and restore the manual two-API setup:

```bash
helm --kube-context kind-bankflow-lab -n bankflow-lab upgrade bankflow \
  deploy/helm/bankflow --reuse-values --set autoscaling.enabled=false \
  --set api.replicas=2 --wait --timeout 5m
```

References: [Kubernetes HPA](https://kubernetes.io/docs/concepts/workloads/autoscaling/horizontal-pod-autoscale/),
[Metrics Server](https://kubernetes-sigs.github.io/metrics-server/).

## Optional OCI OKE deployment (no cloud creation by this chart)

The existing [IAM Reliability Lab OCI Terraform module](https://github.com/pavankumarpadala24/iam-reliability-lab/tree/oracle-infrastructure-upgrade/infra/oci-oke)
provides separately approved/created OKE infrastructure. Use its dedicated
kubeconfig and never use this sandbox chart on a production namespace. Actual
OKE provisioning and cloud workload validation require your own account,
authorization, available capacity, and reviewed costs.

- Build both images for the OKE worker architecture and push to an authorized
  registry (e.g. OCIR). Pass immutable image references; do not publish credentials.
- Use an independent checkout/private credentials for this cloud lab. Create
  a registry pull secret if required; never store the registry token in values.
- Inspect the available StorageClass and its reclaim policy. Set the appropriate
  OKE block volume class in a local values file; it may create billable storage.
- Select the OKE context explicitly. Use the same namespace/release names with
  the preparation script and smoke checker. Do not create a public LB/Ingress.

```bash
export KUBECONFIG="$HOME/.kube/iam-oke-lab"
export OKE_CONTEXT="$(kubectl config current-context)"
kubectl --context "$OKE_CONTEXT" get nodes -o wide
kubectl --context "$OKE_CONTEXT" get storageclass
bash scripts/prepare-kubernetes.sh "$OKE_CONTEXT"
# Replace placeholders with your reviewed, accessible registry references/class.
helm --kube-context "$OKE_CONTEXT" -n bankflow-lab upgrade --install bankflow \
  deploy/helm/bankflow --wait --timeout 8m \
  --set-string api.image=REGISTRY/BANKFLOW-API:VERSION \
  --set-string ui.image=REGISTRY/BANKFLOW-UI:VERSION \
  --set-string database.storageClass=YOUR_STORAGE_CLASS
python3 scripts/kubernetes-smoke.py --context "$OKE_CONTEXT"
```

Add `--set-string 'imagePullSecrets[0].name=YOUR_PULL_SECRET'` to Helm if
a private registry needs it. The initial chart installation does not claim an
actual OCI run. Production-grade ingress, external database/multi-zone database
HA, managed secrets, backup/restore, dedicated TLS for internal hops, autoscaling,
policy enforcement and monitoring integration are separate improvements. The local HPA drill validates
controller behavior; on OKE a suitable secure metrics API and cloud capacity
remain to be tested.

## Cleanup

```bash
helm --kube-context kind-bankflow-lab -n bankflow-lab uninstall bankflow
kubectl --context kind-bankflow-lab -n bankflow-lab get pvc
```

The retained PVC remains until deliberately deleted; only delete synthetic data
after preserving evidence. To remove the entire disposable kind cluster (including
its synthetic data and namespace), run `kind delete cluster --name bankflow-lab`.
Never delete the OCI cluster through these commands; follow the OCI Terraform
runbook and verify cloud volumes are released.
