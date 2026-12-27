# Security remediation and release gate

The baseline scan completed four phases with 23 CRITICAL image findings, 134 HIGH image findings and 9 HIGH infrastructure findings (30 policy violations; 21 fixable critical plus 9 configuration findings).

The remediation migrates the API from Spring Boot 3.5 to 4.1.3 and pins Tomcat 11.0.29, updates the optional OpenTelemetry Java agent to 2.31.1, and patches the Java runtime OS packages. The UI installs updated Nginx and OS packages from Alpine 3.23 instead of inheriting an outdated Nginx layer. The servlet framework is upgraded as a coherent BOM rather than mixing Spring 6 and 7 dependencies.

The API, UI, PostgreSQL, Jaeger and Collector have explicit non-root security contexts, dropped capabilities, no privilege escalation, RuntimeDefault seccomp and read-only root filesystems. Writable mounts are narrowly scoped to temporary files, the PostgreSQL Unix socket and its existing data PVC. The UI listens on unprivileged container ports 8080/8443. External Compose ports and the Kubernetes Service ports remain unchanged.

The Trivy CI job uses enforcement mode. It fails on a fixable CRITICAL image vulnerability, a HIGH/CRITICAL configuration finding, any secret, or an incomplete scan. HIGH image vulnerabilities and CRITICAL findings without a recorded fix remain visible in the report; a policy pass is not a claim that there are no vulnerabilities. The scan covers the two application images, rendered chart, telemetry manifests and tracked source, **not** every third-party runtime image or the Argo CD installation. No CVE ignore list or scan suppression was introduced.

## Verify locally without a cloud account

From a clean checkout of the reviewed upgrade commit, with Docker Desktop running:

```bash
revision=$(git rev-parse --short=12 HEAD)
docker build --pull -f backend/Dockerfile.otel -t "bankflow-api:gitops-$revision" backend
docker build --pull -t "bankflow-ui:gitops-$revision" frontend
python3 scripts/trivy-lab.py --enforce
cat test-results/trivy/summary.md
```

To verify the upgraded GitOps deployment, run `bash scripts/start-gitops.sh` and then `python3 scripts/gitops-tracing-check.py`. This uses the isolated existing bankflow-gitops cluster, exact commit-tagged images, and preserves the PVC; no cluster deletion or volume removal is required. It rolls the workloads, including the single PostgreSQL pod, so a short interruption is possible. Do not run the new Helm chart with an old image; rebuild both images first. On an 8 GB laptop avoid running multiple labs simultaneously.

CI runs the existing unit, application, Kubernetes, reliability, Vault and GitOps regressions. The GitOps verification additionally checks the live security contexts and the UID/read-only root mount of the shell-capable containers. The distroless telemetry images are verified via their live pod security contexts and readiness. Compare the new sanitized scan evidence with the baseline; further remediation and updated package availability may be needed.
