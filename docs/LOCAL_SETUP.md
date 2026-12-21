# BankFlow · Local setup and testing

A Java 17, Spring Boot, Angular and PostgreSQL portfolio application with maker-checker approvals, JWT login, INR limits, review notes and an audit trail. Use fictional data only.

## Already running Phase 3 on port 8082?

Run commands from the repository root. Leave the Phase 3 application running. In a new Terminal tab run the following commands.

```bash
cd ~/Downloads/BankFlow-GitHub
bash preview.sh
open http://localhost:8083
```

The preview builds only the new Angular and Nginx container. It joins the local bankflow3_default Docker network and reads the same API as Phase 3. Use your existing passwords. A new sign-in is required. Both versions share the same sandbox ledger, so decisions made on either screen affect both. Refresh other tabs to see changes. Close the original transfer dialog before reviewing the transfer in the new interface. If Phase 3 is restarted, rerun the preview script.

To stop the new UI alone, run `docker compose -p bankflow4ui -f ui-only.yaml down` from this folder. The original backend stays in place.

## Analytics

- The date selector filters decisions by their audit timestamps in India Standard Time. Seven days includes today and six preceding calendar days. Refresh after midnight or after another user makes a change.
- Posted amount sums completed payments exactly once. Sent and received bars show the two sides of the same posted transfers. Their scale uses the largest amount in either direction for the period.
- The average review time measures the interval from submission to approval or rejection, rounded to minutes. A dash means no decisions occurred in the period.
- Awaiting review is a live list of pending transfers across all dates in the most recent snapshot. Open one to see the risk flags or enter a decision. The input shows how many characters are still needed. The overlay now sits above the account meters on desktop and mobile.
- These views use the existing snapshot API and calculate totals locally in whole paise. A future high-volume implementation could aggregate in SQL and paginate the review list.

## Independent installation

Use this mode only if you want a separate Phase 4 database. Stop the preview first because both use port 8083. Run `bash start.sh --fresh` for sample data or `bash start.sh --copy` to import a one-time copy from a running Phase 3 database. The latter does not sync future changes. Subsequent starts use `bash start.sh`. Open the local .env file with `open -e .env`. The test workflow uses standalone mode on a disposable database.

## Sign in

| Username | Use the value after the equals sign | Allowed actions |
|---|---|---|
| maya | MAKER_PASSWORD in .env | View accounts and events, submit transfers |
| ravi | CHECKER_PASSWORD in .env | View accounts and events, approve or reject pending transfers |

The preview uses the Phase 3 .env in its original folder. Standalone mode generates separate local passwords. Keep .env private. Do not paste it into chat, commit it to Git or use personal passwords. This is a local software project with fictional funds. The simple password setup, HTTP and single API process are intended only for a local sandbox.

## Try a flagged transfer

1. Sign in as maya. If the Phase 3 snapshot contains the three completed payments, the total should be ₹14,09,500. The previously posted ₹1,20,000 allocation will display a high-value label retrospectively. Its status and original events are unchanged.
2. Submit a ₹1,00,000 transfer from Operations to Payroll with reference "Review exercise". No funds move at submission.
3. Sign out. Sign in as ravi. Select Flagged and open the pending transfer. Both decision buttons remain disabled until you enter at least eight characters. Enter "Awaiting invoice" and reject it.
4. Verify the audit log shows the note and REJECTED. The account balances should not have changed.
5. In standalone mode, for an optional read-only check run `python3 scripts/verify.py`. It uses the local demo credentials, checks that both roles and the unauthenticated request receive the expected API responses, then prints the total. It does not submit a valid order.

## Sandbox rules

| Trigger | Result |
|---|---|
| At least ₹1,00,000 | High value |
| Third or later submission from the same source within ten minutes | Rapid activity |
| Either flag on a pending transfer | Checker must give a reason of 8–240 characters before approval or rejection |
| Total outgoing payments above ₹5,00,000 per source in a calendar day | Block the request or approval. Reset at midnight India time |

These are illustrative rules for fictional funds. A flag asks for human review and does not establish fraud. The Flagged filter includes historical transfers. Rapid activity is recorded at submission for new orders only. Previous submissions count toward the window, including rejected requests. A retry using the same idempotency key does not count twice. Older decisions have no retroactive note requirement.

Only posted debits consume the daily allowance. Incoming payments do not restore it. The daily limit is rechecked on approval under ordered account locks. If a competing approval consumed the allowance, the second transfer stays pending. A checker can reject it or try again after the reset. Refresh the dashboard to update displayed limits after midnight.

For the decision endpoint, send a JSON object with decision (APPROVE or REJECT) and note. The API validates flagged decisions independently of the UI. The note is stored with the finalized transfer and shown beside the corresponding audit event.

## Development notes

- Angular uses a login form and keeps the access token in memory. Refreshing or signing out clears the client session. There are no cookies or persistent browser tokens. Sign-out does not revoke a previously copied token server-side.
- Spring Security checks passwords with BCrypt and issues signed JWTs with a 15-minute lifetime. An API restart generates a new signing key. The backend derives the actor and role from the validated token, and the ledger enforces authorization. No role is accepted in a transfer request.
- The API accepts POST /api/login with username and password. Protected calls use an Authorization bearer header. GET /api/snapshot returns balances, transfers and events. POST /api/transfers requires a UUID Idempotency-Key header and JSON with source, destination, amount in integer paise and memo. POST /api/transfers/{id}/decision accepts APPROVE or REJECT in the decision field. Both transfer endpoints require the X-BankFlow header set to 1.
- PostgreSQL stores the workflow. Pending orders do not reserve balances. Approval locks both accounts in ascending ID order and checks funds again. The balance updates, status and event commit together.
- Nginx proxies the API. Docker builds the backend with Maven and runs the Java tests before packaging. The Angular build runs in the frontend image.

## Troubleshooting

- If Phase 3 is stopped, run `cd ~/Downloads/BankFlow-Phase3 && bash start.sh` and rerun the preview from the Phase 4 directory.
- In standalone mode, check containers with `docker compose -p bankflow4 ps`. For logs use `docker compose -p bankflow4 logs --tail 80 api ui`. Avoid sending .env, passwords or bearer tokens.
- Stop a standalone deployment with `docker compose -p bankflow4 down`. The volume stays available. Avoid the -v flag when preserving data.
- Standalone passwords are stored in the local .env file and passed to the API container. To rotate them, edit both values to distinct random strings and rerun `bash start.sh`.

## Tests

From this directory run `sh scripts/check-core.sh` with a JDK, and `node scripts/check-session.mjs` plus `node scripts/check-analytics.mjs` with Node 24. The session checks simulate HTTP responses. Docker additionally runs the Spring login round-trip and domain tests during the build. The GitHub Actions workflow builds a disposable seeded stack and runs Playwright and concurrent HTTP checks. The UI and integration scripts create and review transfers, so run them only on test data.
