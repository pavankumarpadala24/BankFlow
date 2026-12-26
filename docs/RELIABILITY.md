# BankFlow reliability lab

This optional, isolated engineering exercise demonstrates multiple API
instances, read resilience, load testing, network fault injection, and
asynchronous PostgreSQL replication. BankFlow is a simulated ledger; never
connect this stack to a real payment network or use real customer information.

## Architecture

```mermaid
flowchart LR
  Browser["Browser / k6"] --> Nginx["Nginx :8084"]
  Nginx --> A["Spring Boot api-a"]
  Nginx --> B["Spring Boot api-b"]
  A --> T["Toxiproxy :15432"]
  B --> T
  T --> P[("PostgreSQL 16 primary")]
  P -->|"Asynchronous WAL"| S[("Read-only standby")]
  Control["Loopback fault control :8475"] --> T
  M["One-shot schema migration"] --> P
```

The same private, randomly generated HS256 key and sandbox passwords are supplied
to both APIs. Tokens issued on one instance work on the other. Nginx
round-robins traffic; only the idempotent GET snapshot endpoint can be retried
against another API on a gateway failure. Nginx does not retry payment POSTs
or retry an application's 503. All application queries, including snapshots,
still use the primary, so the UI never presents an asynchronously stale balance
as authoritative. Standby use is restricted to the replication drill.

## Isolation and startup

Requirements: Docker Engine with Compose v2, Bash, Python 3.9+, OpenSSL and curl.
For local k6, install k6 separately; CI uses a versioned Docker image.

```bash
bash scripts/start-reliability.sh
```

Open http://127.0.0.1:8084 and log in as maya (maker) or ravi (checker) using
the passwords in the ignored `.env.reliability` file. Never publish or commit
that file. The primary and standby volumes belong to the
`bankflow-reliability` Compose project, **not** the normal `bankflow4` project.
The normal port 8083 remains unchanged. The proxy's control API is unauthenticated
but bound to loopback for this local exercise; keep it private.

Use these wrappers in commands below:

```bash
lab() {
  docker compose --env-file .env.reliability \
    -f compose.reliability.yml -p bankflow-reliability "$@"
}
lab ps
lab logs --tail 50 api-a api-b db standby
```

The schema migrates once using a separate container before either API starts.
The standby takes a streaming base backup from the primary using a dedicated
replication role and physical slot, then starts with `standby.signal`.
Restarting reuses its named volume. The slot is limited to 256 MB of retained WAL;
a prolonged disconnected standby might need a fresh base backup.

## Failure policy

| Concern | Implementation | Boundary |
| --- | --- | --- |
| Connection / query timeout | JDBC connection 2s, socket 3s, Hikari acquisition 1.5s, JDBC statement 3s, read transaction 4s | Per operation/attempt bounds, not a hard total request deadline |
| Retry | Resilience4j: at most 3 attempts, exponential delays of 150ms and 300ms for qualified transient/dependency errors | GET snapshot only; each attempt gets a new read-only transaction |
| Circuit breaker | Four-call window, 50% failure threshold, 15s open wait, two half-open probe calls | Each API has independent in-memory state |
| Unavailable ledger | HTTP 503 + Retry-After, no stale balance returned | No claim of successful write on timeout |
| Gateway retry | Nginx may retry safe snapshot GET on transport / 502 / 504 errors | No application 503 retries or POST retries |
| Database consistency | Existing advisory and row locks, idempotency keys, repeatable-read snapshot and atomic posting | One primary; asynchronous standby is not automatic HA |

`GET /api/reliability` (authenticated) returns replica ID, breaker state,
recent-window successes/failures and rejected read counts, plus retry metrics.
`GET /api/snapshot` includes `X-BankFlow-Instance` so a client can confirm
routing. These are in-memory diagnostic counters, not centralized monitoring.

## Reproducible exercises

Run from the repository root. These checks post a tiny fictional transfer to
the isolated ledger and change the isolated proxy configuration; do not run
them against another stack.

```bash
set -a
source .env.reliability
set +a
python3 scripts/reliability-check.py
```

The integration harness checks:
- The same JWT is accepted by both replicas.
- Two concurrent submissions with the same idempotency key return the same
  transfer; competing approvals leave one posted event and conserve balances.
- After writing, the primary's WAL position is replayed on the read-only standby.
  The posted transfer, single audit event and account total match.
- A downstream network stall results in a bounded read failure with HTTP 503.
- Disabling the PostgreSQL proxy trips both circuit breakers, rejected reads
  return quickly, and clearing the fault allows half-open probes and recovery.
- Stopping api-a leaves GET snapshots available through api-b. Restarting it
  allows both replicas to serve the same authenticated session again.

The tests restore the toxic/proxy and stopped API in cleanup blocks. If a run is
interrupted, see the recovery commands below.

### Load testing

```bash
set -a
source .env.reliability
set +a
mkdir -p test-results/reliability
k6 run --summary-export=test-results/reliability/k6.json reliability/k6/snapshot.js
```

The default test targets 20 snapshot requests per second for 20 seconds, with
up to 30 virtual users. Login happens once in setup; a token is shared across
the read-only load. The acceptance thresholds are p95 < 1,000 ms, HTTP failure
rate < 1%, check success > 99%, and zero dropped iterations. They are test
targets, not measured throughput or a production SLA. The script can vary
`BANKFLOW_RATE` and `BANKFLOW_DURATION` (keep the test under the 15-minute token lifetime). These intentionally do not start with the reserved `K6_` prefix. Avoid `--duration`, `--vus`, `K6_DURATION` and similar k6 execution shortcuts, which can replace the arrival-rate scenario. The script aborts if the active scenario is not the configured `baseline` constant-arrival-rate executor.

For example, run a 60-second test targeting 500 reads per second:

```bash
unset K6_DURATION K6_VUS K6_ITERATIONS K6_STAGES
k6 run -e BANKFLOW_RATE=500 -e BANKFLOW_DURATION=60s reliability/k6/snapshot.js
```

Verify the startup output names `baseline` and reports `500.00 iterations/s`. A `default` scenario with one VU is not this workload.
Use the actual JSON run summary to record HTTP request rate, p95, error and
check rates, and dropped iterations. No results are committed in advance.

The [reliability workflow](../.github/workflows/reliability.yml) runs Java
unit tests, isolated integration drills and k6, preserving the measured text/JSON
outputs as an Actions artifact. The existing BankFlow workflow continues to
test the normal app.

## Operator runbook

1. **Read failures (503):** inspect both API logs and authenticated
   `/api/reliability`. Check whether Toxiproxy is enabled, the primary is
   accepting connections, and the circuit is OPEN. Do not hammer the endpoint
   or replay approval writes automatically.
2. **Clear a leftover laboratory fault:** remove the named test toxic if
   present and enable the proxy. Allow the 15-second circuit wait and two
   successful half-open probes.
3. **One replica unavailable:** inspect `lab ps` and API logs; restart only
   that replica. Verify the instance header and the other replica's reads.
4. **Replication delayed:** check receiver state and byte lag using the commands
   below. Do not route payment reads to the standby while it is stale.
5. **Unknown outcome for a write:** reconnect and inspect the transfer and audit
   trail. Submissions can be safely reconciled using the original idempotency key;
   an approval conflict after a lost response requires inspecting the recorded
   status. The system never automatically retries payment writes.

```bash
# Reset just the lab proxy (if toxic exists, DELETE it first).
curl -sS -X DELETE http://127.0.0.1:8475/proxies/postgres/toxics/lab_read_stall
curl -fsS -X POST -H 'Content-Type: application/json' \
  -d '{"enabled":true}' http://127.0.0.1:8475/proxies/postgres
lab start api-a api-b

# Replication state and WAL lag, without exporting credentials:
lab exec -T db psql -U bankflow -d bankflow -X -c \
  "SELECT application_name,state,sync_state,pg_wal_lsn_diff(pg_current_wal_lsn(),replay_lsn) AS lag_bytes FROM pg_stat_replication"
lab exec -T standby psql -U bankflow -d bankflow -X -c \
  "SELECT pg_is_in_recovery(),pg_last_wal_replay_lsn()"
```

Stop the isolated stack without removing data:

```bash
lab down
```

For an intentional full reset of **only the disposable reliability lab**, use
`lab down -v`, then run the startup script again. This deletes the lab's
synthetic data; it never targets the normal BankFlow project. Preserve any
measurements or evidence first. A standby slot invalidation after lengthy
downtime requires reinitialization; no automatic data deletion or promotion
is implemented.

## Limitations and interview claims

The two application replicas and database pair still run on one host. A local
disk/host outage can affect both databases. Physical replication is asynchronous;
there is no automatic promotion, fencing, cross-region durability, backups,
load-balanced writes, production-grade secret management, TLS or encryption
at rest. This is neither production on-call experience nor evidence of a
production recovery objective. Only describe a successful drill or measured
performance result after running the corresponding test and inspecting its
output. For design background: [Resilience4j retry](https://resilience4j.readme.io/docs/retry),
[PostgreSQL 16 base backup](https://www.postgresql.org/docs/16/app-pgbasebackup.html),
[Toxiproxy](https://github.com/Shopify/toxiproxy),
[Nginx upstream](https://nginx.org/en/docs/http/ngx_http_upstream_module.html),
and [k6 results](https://grafana.com/docs/k6/latest/results-output/).
