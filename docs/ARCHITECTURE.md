# Architecture

[Project overview](../README.md) · [Local setup](LOCAL_SETUP.md) · [HTTP API](API.md)

## Request path

```mermaid
flowchart TD
    UI["Angular 20 dashboard"] --> Proxy["Nginx on localhost"]
    Proxy --> Auth["Spring Security"]
    Auth --> Login["Login and JWT issuance"]
    Auth --> Api["Spring REST controller"]
    Api --> Rules["Transfer and review rules"]
    Rules --> Store["Spring JDBC"]
    Store --> DB[("PostgreSQL 16")]
```

Docker Compose exposes only the web container at `127.0.0.1:8083`. Nginx serves the Angular build and sends `/api/` requests to `api:8080`. The API connects to `db:5432` on the Compose network.

The browser sends credentials at sign-in and keeps the access token in memory. The API takes the actor and role from the validated token. The REST controller sets the transaction boundary. The domain code uses a storage interface so the same rules can be exercised with the database or the in-memory test store.

## Payment state machine

```mermaid
stateDiagram-v2
    [*] --> Pending: Valid maker submission
    Pending --> Pending: Failed funds or limit check
    Pending --> Posted: Checker approves and checks pass
    Pending --> Rejected: Checker rejects
    Posted --> [*]
    Rejected --> [*]
```

Both decisions require a note of 8 to 240 characters when a risk rule applies. A missing note leaves the transfer pending. A second decision on an already finalized transfer returns a conflict.

## Data model

| Table | Responsibility | Constraints |
| --- | --- | --- |
| `accounts` | Current balance in paise per account | Integer ID and nonnegative balance |
| `transfers` | Order, maker, status, creation time, rapid-activity flag and checker note | UUID primary key, different source and destination, foreign keys to accounts and a bounded amount |
| `events` | Actor, action and timestamp for each workflow step | Transfer foreign key and one row per transfer and action |

The [schema](../backend/src/main/resources/schema.sql) indexes submissions by source and time, and posted events by time and transfer. The high-value flag comes from the order amount. Rapid activity is evaluated once at submission, so it remains visible after the ten-minute window closes.

## How retries work

An idempotency key can arrive twice before the first transaction has inserted a row. PostgreSQL cannot row-lock a missing transfer. The store first takes a transaction-scoped advisory lock using the most significant 64 bits of the UUID. It then looks up the full UUID with `FOR UPDATE`. This serializes first submissions for the same key. Different UUIDs that share those bits may wait for each other, but the lookup still distinguishes them.

The same maker and identical order receive the existing transfer. A changed request under an existing key fails with 409. Only a new submission writes a `SUBMITTED` event.

## How a posting stays consistent

1. Lock the transfer by request ID and verify its pending state.
2. Confirm that a checker other than the maker is making the decision.
3. Acquire both account rows in ascending account ID order. Recheck funds and the source account's posted debits since midnight in India.
4. Update the balances in whole paise. Save the decision, note and timestamped event in the same transaction.

If two approvals compete for a single remaining allowance, the second operation waits for the account lock and checks the updated totals. The tests cover conflicts for the same transfer, competing requests against a balance and concurrent requests over the daily cap.

## Reporting and audit history

The snapshot endpoint reads accounts, remaining allowances, transfers and events under PostgreSQL `REPEATABLE READ`. This gives the dashboard a consistent view across multiple queries while other users can continue posting.

The client joins events to transfers by UUID. For example, a payment submitted at 23:55 IST and approved at 00:05 IST has a ten-minute review time. It counts toward the second day's posted amount and outgoing allowance. A rejection contributes to review time and rejection count only. The pending queue always spans all dates.

## Read the code

| Concern | Entry point |
|---|---|
| Authentication | [BankFlow.java](../backend/src/main/java/dev/bankflow/BankFlow.java) and [Login.java](../backend/src/main/java/dev/bankflow/Login.java) |
| Transaction boundaries | [Api.java](../backend/src/main/java/dev/bankflow/Api.java) |
| Business rules | [Ledger.java](../backend/src/main/java/dev/bankflow/Ledger.java) |
| SQL and locking | [PgStore.java](../backend/src/main/java/dev/bankflow/PgStore.java) and [schema.sql](../backend/src/main/resources/schema.sql) |
| Angular workflow | [desk.ts](../frontend/src/desk.ts) and [session.ts](../frontend/src/session.ts) |
| Dashboard calculations | [analytics.ts](../frontend/src/analytics.ts) |
| Concurrency tests | [integration.py](../scripts/integration.py) |

## Scope and trade-offs

- Pending requests do not reserve funds. An approval can fail after a valid submission.
- The database uses mutable balances and a workflow event history. A double-entry journal and reconciliation would support stronger accounting guarantees.
- Sessions last 15 minutes. Refreshing the browser clears its session. Sign-out does not revoke a copied token. A single API process generates a new signing key on restart.
- The client downloads a complete snapshot. Larger datasets would benefit from paginated queries and server-side reporting.
- Docker Compose binds the UI to loopback. Keep the demo local and use only synthetic records.

## Optional reliability deployment

The default deployment above is still single-instance. The separate
[reliability lab](RELIABILITY.md) adds two API replicas behind Nginx and a
shared sandbox JWT key, read-only Resilience4j retry/circuit breaking,
live dependency fault injection, a PostgreSQL streaming standby and k6 load
tests. It uses distinct credentials, volumes and ports.
