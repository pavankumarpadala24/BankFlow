# BankFlow

**A two-person payment approval sandbox built with Java 17, Spring Boot, Angular and PostgreSQL.**

One user requests an INR transfer and a second user reviews it. Approval updates both balances and records an audit event in a single database transaction. Rejection keeps the money in the source account and preserves the reviewer's decision.

[Run locally](#run-locally) · [Architecture](docs/ARCHITECTURE.md) · [API](docs/API.md) · [Tests](#verification)

<table>
<tr><td width="50%"><img src="docs/images/transfers.png" alt="BankFlow transfer activity showing three posted transfers and account balances"></td><td width="50%"><img src="docs/images/analytics.png" alt="Analytics for three posted payments, one rejection and a 24 minute average review"></td></tr>
<tr><td>Transfer history in the maker view</td><td>Review outcomes and account flows</td></tr>
</table>

## Run locally

Use Docker Compose v2, Bash, OpenSSL and curl. Run from the repository root on a machine with port 8083 free.

```bash
bash start.sh --fresh
```

Open [BankFlow on localhost](http://localhost:8083). The first run generates two passwords in the local `.env` file. On macOS, use `open -e .env` to view them privately.

| Login | Password variable | Task |
| --- | --- | --- |
| `maya` | `MAKER_PASSWORD` | Submit a transfer |
| `ravi` | `CHECKER_PASSWORD` | Approve or reject a pending request |

Use `bash start.sh` for later starts and `docker compose -p bankflow4 down` to stop without deleting the database. The fresh option seeds an empty database and leaves existing data intact. If you are already running the shared preview, see [local setup](docs/LOCAL_SETUP.md).

## Walk through a flagged payment

1. As Maya, request ₹1,50,000 from Operations to Payroll with the reference **Vendor payment**. Check that the balances have not changed.
2. Sign out and sign in as Ravi. Open **Flagged** and find the pending payment by its reference.
3. Enter **Awaiting invoice verification** and reject the request. Verify the reason appears in the audit log.
4. Open **Analytics**. The rejection count should rise by one while the posted amount stays the same.

The screenshots show an example session with fictional funds. A new database starts with two pending requests.

## Engineering decisions

| Problem | Implementation |
| --- | --- |
| Duplicate submissions | A UUID identifies each request. Reusing the same key and payload returns the existing transfer. Reusing the key with a different payload returns a conflict. |
| Competing approvals | The service locks the transfer and both accounts in a consistent order, then checks the available balance and daily allowance again. |
| Review policy | Payments of ₹1,00,000 or more and the third request from an account in ten minutes trigger a review note requirement. The daily outgoing limit is ₹5,00,000 per source account. |
| Role enforcement | The API uses Spring Security and a signed JWT. Server-side rules distinguish the maker from the checker. |
| Reporting | The dashboard uses decision timestamps in India Standard Time. Only posted events count toward the posted amount. |

## Verification

Run the domain and client checks with a JDK and Node 24.

```bash
sh scripts/check-core.sh
node scripts/check-session.mjs
node scripts/check-analytics.mjs
```

With the standalone stack running, `python3 scripts/verify.py` checks the sign-in and role boundaries without moving funds. The [GitHub Actions workflow](.github/workflows/check.yml) builds the containers, runs Java tests, exercises the interface with Playwright and tests concurrent API operations on disposable data. The integration tests change the test ledger.

## Scope

BankFlow is a local portfolio application with simulated payments. It does not connect to financial institutions. Flags are review prompts and do not establish fraud. For design limits and future work, see [architecture notes](docs/ARCHITECTURE.md#scope-and-trade-offs).
