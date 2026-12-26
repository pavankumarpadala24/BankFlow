# BankFlow

[![BankFlow checks](https://github.com/pavankumarpadala24/BankFlow/actions/workflows/check.yml/badge.svg?branch=main)](https://github.com/pavankumarpadala24/BankFlow/actions/workflows/check.yml)

**BankFlow is a full-stack banking sandbox for two-person payment approvals.** A maker requests an INR transfer. A checker reviews the request, explains flagged decisions and either posts or rejects the payment. Both users can follow the money through account balances, the audit log and the analytics dashboard.

[Skills](#skills-demonstrated) · [Quick start](#quick-start) · [Demo](#try-both-outcomes) · [Architecture](docs/ARCHITECTURE.md) · [API reference](docs/API.md) · [Testing](docs/LOCAL_SETUP.md#testing)

<table>
<tr>
<td width="50%"><a href="docs/images/transfers.png"><img src="docs/images/transfers.png" alt="Transfers dashboard with account balances, daily allowances and payment history"></a></td>
<td width="50%"><a href="docs/images/analytics.png"><img src="docs/images/analytics.png" alt="Analytics dashboard with posted amounts, review times and flows by account"></a></td>
</tr>
<tr><td><strong>Transfers</strong> · Review account activity and limits</td><td><strong>Analytics</strong> · Compare decisions and account flows</td></tr>
</table>

The screenshots show an example session. A new database starts with three fictional accounts and two pending requests. BankFlow runs locally and has no connection to a bank or payment network.

## Skills demonstrated

| Area | What to look for in the code |
| --- | --- |
| Java 17 and Spring Boot 3.5 | [REST endpoints](backend/src/main/java/dev/bankflow/Api.java) own transaction boundaries. A separate [Java domain model](backend/src/main/java/dev/bankflow/Ledger.java) enforces payment rules and role checks. |
| Authentication and authorization | [Spring Security](backend/src/main/java/dev/bankflow/BankFlow.java) checks BCrypt passwords. [Login](backend/src/main/java/dev/bankflow/Login.java) issues 15-minute JWTs with the user's role. |
| PostgreSQL 16 and Spring JDBC | The [schema](backend/src/main/resources/schema.sql) constrains balances and events. [Database locks](backend/src/main/java/dev/bankflow/PgStore.java) coordinate duplicate requests and concurrent approvals. |
| Angular 20 and TypeScript | A [role-aware dashboard](frontend/src/app.html) supports filtering, validation and review dialogs. The [session client](frontend/src/session.ts) handles expiry and sign-out. |
| Data analysis | [Analytics](frontend/src/analytics.ts) joins decisions to transfers, groups flows by account and computes average review time using Indian calendar days. |
| Docker, Nginx and CI | [Docker Compose](compose.yaml) runs the database, API and web UI. [Nginx](frontend/nginx.conf) proxies API calls. [GitHub Actions](.github/workflows/check.yml) runs Java, Node.js, Playwright and concurrent HTTP checks. |

## Security and performance lab (optional)

See [verified TLS, mounted secrets, SQL plans and comparative k6 tests](docs/SECURITY_PERFORMANCE.md).

## Kubernetes and Helm lab (optional)

See [Kubernetes/Helm deployment, rollout and PVC reliability drills](docs/KUBERNETES.md).

## Reliability lab (optional)

A separate Docker Compose stack runs two Spring Boot APIs behind Nginx, with
shared sandbox JWT signing, a PostgreSQL streaming standby, and Toxiproxy between
the APIs and the primary. The existing single-instance setup on port 8083 remains
available. The reliability lab uses a different project, volume set, credentials
and loopback port (8084).

- [Reliability architecture, checks and troubleshooting](docs/RELIABILITY.md)
- [Resilience policy and unit tests](backend/src/main/java/dev/bankflow/SnapshotResilience.java)
- [Fault-injection and replication integration checks](scripts/reliability-check.py)
- [k6 baseline and acceptance thresholds](reliability/k6/snapshot.js)

```bash
bash scripts/start-reliability.sh
```

All results describe local synthetic transactions. See the reliability workflow
artifacts for actual measured results; no benchmark numbers are claimed until a
run has completed.


## Quick start

With Git, Bash, Docker Compose v2, OpenSSL and curl installed, start Docker and run these commands with port 8083 free.

```bash
git clone https://github.com/pavankumarpadala24/BankFlow.git
cd BankFlow
bash start.sh --fresh
```

Open [BankFlow at localhost:8083](http://localhost:8083). Read the generated passwords in the local `.env` file with a text editor. Keep this file private.

| Username | Password variable | Role |
| --- | --- | --- |
| `maya` | `MAKER_PASSWORD` | Maker · submit a transfer |
| `ravi` | `CHECKER_PASSWORD` | Checker · approve or reject a request |

Stop with `docker compose -p bankflow4 down` and restart with `bash start.sh`. The database persists. Even `--fresh` preserves existing transfers. See [local setup](docs/LOCAL_SETUP.md) for troubleshooting and previous-version options.

## Try both outcomes

On a newly seeded database, the following exercise shows exactly when money moves.

1. Sign in as **maya**. Choose **New transfer** and send ₹1,000 from Operations to Payroll with the reference **Team expenses**. Submit for review. Both balances stay unchanged.
2. Sign out and sign in as **ravi**. Review **Team expenses** and select **Approve transfer**. Operations falls from ₹3,25,000 to ₹3,24,000. Payroll rises from ₹1,84,500 to ₹1,85,500.
3. Select **Flagged** and review the seeded **Quarterly allocation** for ₹1,20,000. Enter **Awaiting signed allocation** and select **Reject**. The balances stay as they were after step 2.
4. Open **Audit log** to find the maker, checker and review note. In **Analytics**, select **All time**. Expect ₹1,000 posted, one rejection and **Payroll top-up** still awaiting review.

## Payment rules

- **Two-person review.** Only a checker can decide a pending request. Approval updates both balances, the transfer status and the audit history in one database transaction.
- **Review flags.** An amount of ₹1,00,000 or more, or a third or later request from one account within ten minutes, requires a note of 8–240 characters for either decision. Flags prompt human review.
- **Daily limit.** Each source account can send up to ₹5,00,000 per day, resetting at midnight IST. Pending requests reserve no money. Approval checks the available balance and allowance again under lock.
- **Safe retries.** Retrying the same order with the same UUID returns the existing transfer. A changed order with that UUID returns a conflict. The API uses integer paise throughout.

See [how concurrent approvals work](docs/ARCHITECTURE.md#how-a-posting-stays-consistent) and [how to retry a request](docs/API.md#submit-a-transfer).

## Verification

Run the fast checks from the repository root with a JDK supporting Java 17 and Node.js 24.

```bash
sh scripts/check-core.sh
node scripts/check-session.mjs
node scripts/check-analytics.mjs
```

With the standalone app running, `python3 scripts/verify.py` checks login, permissions and policy settings without changing the ledger. The [full test suite](docs/LOCAL_SETUP.md#testing) uses disposable data.

## Project scope

BankFlow is a portfolio project for studying payment workflows. It stores mutable balances and workflow events, uses local credentials and runs a single API instance. Use fictional data only. The [design notes](docs/ARCHITECTURE.md#scope-and-trade-offs) explain the accounting, session and scaling limits.

## Vault-backed secrets lab

See [Local Vault integration](docs/VAULT.md) for TLS Vault, scoped AppRole, KV v2, Agent rendering and persistence verification.

## GitOps, DevSecOps and distributed tracing

See [Argo CD, Trivy and OpenTelemetry/Jaeger](docs/GITOPS_DEVSECOPS_TRACING.md) for the dedicated kind lab, commit-pinned reconciliation, trace correlation and actual security audit.
