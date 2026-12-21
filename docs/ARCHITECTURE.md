# Architecture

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

## How a posting stays consistent

1. Lock the transfer by request ID and verify its pending state.
2. Confirm that a checker other than the maker is making the decision.
3. Acquire both account rows in ascending account ID order. Recheck funds and the source account's posted debits since midnight in India.
4. Update the balances in whole paise. Save the decision, note and timestamped event in the same transaction.

If two approvals compete for a single remaining allowance, the second operation waits for the account lock and checks the updated totals. The tests cover conflicts for the same transfer, competing requests against a balance and concurrent requests over the daily cap.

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
