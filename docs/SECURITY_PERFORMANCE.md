# Security and comparative performance lab

The existing normal deployment on 8083 and reliability deployment on 8084
remain separate. This extension adds an optional secure project on 8443
and controlled comparative benchmarks for the reliability lab.

## Secure deployment

```bash
bash scripts/start-secure.sh
python3 scripts/secure-check.py
```

HTTPS is available on https://127.0.0.1:8443. Trust the generated public CA
only for this development lab (for curl use
`--cacert .bankflow-secure/ca.crt`). Do not disable certificate verification.
The CA signs a loopback HTTPS certificate and a separate PostgreSQL server
certificate. PostgreSQL rejects plaintext TCP clients. JDBC and the physical
standby's WAL receiver use certificate chain and hostname verification
(`sslmode=verify-full`); the standby exposes no TCP listener. Nginx terminates
TLS and then forwards HTTP on a private Compose network; that internal hop is
not TLS. The readiness/verification harness verifies the trusted CA, rejects
untrusted and mismatched hosts, checks actual PostgreSQL TLS sessions, verifies
the replica's encrypted connection and validates both APIs.

`scripts/prepare-secure.sh` creates randomly generated secrets once in
the ignored private host directory `.bankflow-secure/` (mode 0700). The web
login passwords are files `maker` and `checker`, not committed strings.
Docker Compose mounts only the files a service requires; Spring imports its
mounted config tree, and PostgreSQL uses its password file. Because the
non-root application needs to read file-backed Compose secrets, those files are
readable inside the intended containers but protected on the host by the private
directory. The database entrypoint copies its TLS key into a restricted
runtime location. Docker-host administrators can still access these secrets.
No secret values are placed in static container environment variables.
Do not share the CA private key, credentials, logs containing tokens, or
the directory.

This is file-based local secret management, not an external managed vault,
rotation service, encrypted-at-rest storage or production PKI. Certificates
expire after 30 days. For expired certificates or older certificates rejected
by stricter Python/OpenSSL validation (for example, missing Authority Key
Identifier), reissue the two leaf certificates under the existing local CA:

```bash
docker compose -f compose.secure.yml -p bankflow-secure down
bash scripts/prepare-secure.sh --renew-certificates
bash scripts/start-secure.sh
python3 scripts/secure-check.py
```

Do not add `-v` to the stop command: the database volumes must be retained.
The renewal preserves the CA, all private keys, the login passwords, database
passwords and JWT secret. If the CA itself has expired, arrange a separate CA
rotation; leaf renewal cannot fix an expired CA. Strict X.509 verification
remains enabled.
No production banking data or deployment is involved.

Stop the secure project (data retained):

```bash
docker compose -f compose.secure.yml -p bankflow-secure down
```

## SQL optimization

The snapshot now computes daily posted totals in one GROUP BY query, rather
than calling the per-account aggregation separately for every account.
For N accounts this replaces N aggregation round trips with one; the
locked per-account validation in payment posting is deliberately unchanged.
The result remains a repeatable-read snapshot and zero-activity accounts
retain their full daily limit. Whole-ledger snapshots still need pagination
for large deployments.

Run the read-only diagnostic SQL against the isolated reliability lab:

```bash
docker compose --env-file .env.reliability -f compose.reliability.yml \
  -p bankflow-reliability exec -T db psql -U bankflow -d bankflow -X \
  < reliability/sql/snapshot-benchmark.sql
```

The script uses temporary tables with 500 accounts and 100,000 synthetic
transfers/events, compares equivalent output and records actual
`EXPLAIN (ANALYZE, BUFFERS)` plans for the old correlated query approximation
and new grouped aggregation. It is not a production-dataset benchmark: the
old client implementation would additionally incur individual network round
trips. No plan speed-up is claimed without a measured run.

## Controlled single-instance versus two-instance load test

Start the normal isolated reliability deployment (8084) before testing.
The comparison uses the same primary ledger, k6 arrival-rate, virtual-user
limits, endpoint and thresholds. It stops only api-b for the first run,
verifies routing, restarts api-b, verifies both replica IDs, and runs again.
It restores api-b on exit. Do not run in parallel with other traffic, fault
drills or a latency-sensitive workflow.

```bash
bash scripts/start-reliability.sh
BANKFLOW_RATE=500 BANKFLOW_DURATION=60s \
  BANKFLOW_PREALLOCATED_VUS=60 BANKFLOW_MAX_VUS=80 \
  bash scripts/compare-load.sh
```

Use native k6 on macOS; Linux CI can use the versioned k6 container. Results
are saved under `test-results/reliability/compare/`: raw k6 JSON, text and
a compact comparison. The same workload uses 100 requests/s for 20s by
default; higher rates should be increased gradually. Examine errors,
dropped iterations, p95 and counts from each replica. A small fixture at a
low load rate may show no improvement or even slower dual-instance results;
report the observed trade-off, not assumed horizontal scaling. Separate
runs, shared primary and one host limit this experiment.

The security/performance GitHub workflow runs the secure integration,
SQL equivalence/plans and paired k6 tests and uploads measured artifacts.
