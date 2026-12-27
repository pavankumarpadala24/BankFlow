# Local GitOps, DevSecOps and distributed tracing

This upgrade is opt-in. It uses a separate kind cluster named `bankflow-gitops`, its own kubeconfig and private credentials, and no OCI/cloud resources. The existing Compose/Vault and Helm/HPA environments are independent. Stop other local labs temporarily if Docker memory is constrained (do not delete their volumes). A machine with enough memory for kind, Argo CD, two instrumented API replicas, PostgreSQL, Nginx, the collector and Jaeger is needed.

## 1. Argo CD + OpenTelemetry/Jaeger

Install Docker Desktop, git, kind, kubectl, Helm, Python 3 and OpenSSL. On macOS, if required:

```bash
brew install kind kubernetes-cli helm trivy
```

Run from the BankFlow root at a pushed Git commit (the verified labs are available on `main`):

```bash
bash scripts/start-gitops.sh
python3 scripts/gitops-tracing-check.py
```

The bootstrap builds an instrumented Spring Boot image and UI tagged with the exact checked-out Git commit, loads them into the named local kind cluster, creates separate TLS/application secrets, and installs pinned Argo CD. It applies a restricted AppProject and two Applications sourced from the public Git repository at that immutable commit. Argo CD renders the existing Helm chart (with opt-in GitOps values) and independently reconciles telemetry manifests. The script refuses existing Helm ownership and non-loopback Kubernetes API endpoints. It does not change the user's existing kubeconfig or ask for cloud credentials. Re-run bootstrap after pulling a pushed update to build the new immutable image tags and deliberately advance the Applications to the new revision.

The verification checks both Applications Healthy/Synced at exactly that Git commit and inspects non-root, read-only root filesystem, capabilities and seccomp settings on the six ready pods, deliberately changes the two-replica API Deployment to one replica, and waits for Argo CD self-healing to restore two ready pods without manual sync or Helm. The verifier then forwards HTTPS only to loopback and sends authenticated synthetic snapshot requests with real W3C trace IDs. It queries Jaeger by the exact ID and checks for HTTP server spans and linked PostgreSQL JDBC child spans from both pods. An unauthenticated request must be traced as 401 without a linked database operation. Secret values and raw traces are not uploaded; evidence is written to `test-results/gitops/verification.json`.

Inspect the GitOps Applications:

```bash
kubectl --kubeconfig .bankflow-gitops-kubeconfig -n argocd get applications
kubectl --kubeconfig .bankflow-gitops-kubeconfig -n bankflow-lab get pods,pvc
```

After the verifier finishes, optional Jaeger UI (keep the port-forward local):

```bash
kubectl --kubeconfig .bankflow-gitops-kubeconfig -n bankflow-observability port-forward --address 127.0.0.1 svc/jaeger 16687:16686
```

Open http://127.0.0.1:16687 and choose service `bankflow-api`. Select recent traces, or paste a trace ID from the evidence file into the UI. The OpenTelemetry Java agent exports OTLP/HTTP traces to a standalone Collector which batches and deletes known sensitive attributes, then sends OTLP/gRPC to Jaeger. SQL-statement sanitization remains enabled and the collector removes SQL text and selected sensitive attributes. Never feed production secrets or personal data into this demonstration. Jaeger uses transient memory; telemetry is sampled at 100% and internal OTLP is unencrypted for this local synthetic lab. Argo CD runs on one local cluster with no SSO/production HA, auto-prune is off, and the default kind CNI is not a NetworkPolicy enforcement test. No Git credentials, private keys, database passwords or JWTs enter Git.

## 2. Trivy

After the above startup builds the exact images, run:

```bash
python3 scripts/trivy-lab.py
```

This runs actual high/critical vulnerability scans of the instrumented API and UI images, configuration scans of the rendered Helm manifests, telemetry manifests and both Dockerfiles, plus a tracked-source secret scan. It uses a temporary Git archive of HEAD rather than scanning your local ignored credential files. It writes sanitized findings and a policy result to `test-results/trivy/report.json` and `summary.md`. Scanner errors and detected secrets fail the command; vulnerabilities and misconfigurations are reported by default rather than hidden or presented as a pass. The strict mode rejects fixable CRITICAL vulnerabilities, HIGH/CRITICAL configuration findings and any detected secret:

```bash
python3 scripts/trivy-lab.py --enforce
```

Real findings depend on your current image contents and vulnerability database. Investigate and patch the relevant dependencies/base image/manifests; do not treat a completed audit as a clean vulnerability report. The policy logic has a deterministic regression test. CI runs the scan in enforcement mode and fails on policy violations or an incomplete scan. The report remains visible even on failure. See [security remediation](SECURITY_REMEDIATION.md) for the baseline and residual findings. It scans BankFlow's application images/configuration, not every upstream Argo CD/Jaeger/Collector image or a full software supply-chain attestation.

References: [Argo CD automated self-heal](https://argo-cd.readthedocs.io/en/stable/user-guide/auto_sync/),
[OpenTelemetry Java instrumentation](https://opentelemetry.io/docs/zero-code/java/agent/),
[Jaeger local deployment](https://www.jaegertracing.io/docs/2.23/getting-started/),
[Trivy exit-code policies](https://trivy.dev/docs/latest/guide/configuration/others/).

## Cleanup

Stop the Jaeger port-forward using Ctrl-C. After preserving evidence and only when you are finished with the disposable synthetic ledger, delete this exact local kind cluster:

```bash
kind delete cluster --name bankflow-gitops --kubeconfig .bankflow-gitops-kubeconfig
```

Never delete your original `bankflow-lab` or OCI cluster. Keep the private credential directory and kubeconfig protected; do not commit them.
