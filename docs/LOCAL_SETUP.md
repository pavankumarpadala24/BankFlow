# Run BankFlow locally

[Project overview](../README.md) · [API](API.md) · [Architecture](ARCHITECTURE.md)

## Standalone installation

Use Bash with Docker running, Docker Compose v2 supporting `up --wait`, OpenSSL, curl and an available port 8083. The Docker builds include Maven, Java and Node.js. You only need those tools on the host for separate development checks.

From the repository root, run `bash start.sh --fresh`. The script creates a private `.env` if absent, starts PostgreSQL, builds the API and UI, and waits for the login page and protected snapshot endpoint. A 401 response to the unauthenticated snapshot probe is expected.

Open [localhost:8083](http://localhost:8083). Use a local text editor to read the values after the equals signs in `.env`. On macOS, `open -e .env` opens the file.

| Username | Password variable | Access |
| --- | --- | --- |
| `maya` | `MAKER_PASSWORD` | Submit requests and view the ledger |
| `ravi` | `CHECKER_PASSWORD` | Review requests and view the ledger |

Keep passwords and bearer tokens private. Use two distinct generated passwords. To change them, replace both values in `.env` with distinct random strings and run `bash start.sh` again.

| Task | Command |
| --- | --- |
| Start again after the first run | `bash start.sh` |
| Inspect container status | `docker compose -p bankflow4 ps` |
| Read recent API and UI logs | `docker compose -p bankflow4 logs --tail 80 api ui` |
| Stop and keep the database volume | `docker compose -p bankflow4 down` |

The project name is `bankflow4`. All standalone starts use the same named volume on a given Docker host. A second clone can reuse the same database. The `--fresh` option initializes missing data and leaves existing transfers intact. Adding `-v` to the stop command deletes the volume.

## Starting data

The [SQL initialization script](../backend/src/main/resources/schema.sql) creates three accounts on an empty database.

| Account | ID | Starting balance |
| --- | --- | ---: |
| Operations | 4101 | ₹3,25,000 |
| Payroll | 4102 | ₹1,84,500 |
| Reserve | 4103 | ₹9,00,000 |
| **Total** | | **₹14,09,500** |

**Payroll top-up** requests ₹42,500 from Operations to Payroll. **Quarterly allocation** requests ₹1,20,000 from Reserve to Operations. Both start pending. A posting redistributes the total across accounts. Rejection leaves every balance unchanged.

Follow the [two-outcome demo](../README.md#try-both-outcomes) to exercise both paths.

## Reading the dashboard

- **Transfers** shows balances and remaining daily allowances separately. A source needs enough of both to post. Incoming funds increase the balance without restoring outgoing allowance.
- **Flagged** includes historical transfers. The pending alert counts only open requests. Rapid activity includes prior submissions even if rejected. A replay with the same key adds no submission.
- **Audit log** lists events newest first. For a decision, the UI looks up the associated transfer's review note.
- **Analytics** filters by decision date in IST. The seven-day range includes today and six previous calendar days. Sent and received bars represent both sides of each posting. Posted amount counts that payment once.
- **Average review time** covers both posted and rejected requests, rounded to minutes. A dash means no qualifying decisions. **Awaiting review** covers all pending requests across dates.

Use the in-app **Refresh** button after another user's decision or the midnight reset. Reloading the browser clears the in-memory session.

## Testing

| Check | Requirements | Coverage |
| --- | --- | --- |
| `sh scripts/check-core.sh` | JDK supporting Java 17 | Ledger rules, roles, flags, notes and daily reset |
| `node scripts/check-session.mjs` | Node.js 24 | Client requests, expiry, permissions and review validation with simulated HTTP responses |
| `node scripts/check-analytics.mjs` | Node.js 24 | Totals, pending exclusions, review times and IST boundaries |
| `mvn -f backend/pom.xml test` | Maven and JDK 17 | JUnit ledger and login tests, also run during the API image build |
| `python3 scripts/verify.py` | Running standalone app and Python 3 | Login, access controls, flags and thresholds without changing transfers |

### End-to-end checks

[GitHub Actions](../.github/workflows/check.yml) builds a disposable stack. The [Playwright test](../scripts/test-ui.py) exercises both accounts, approvals, rejections, mobile layouts and dashboard totals. The [HTTP test](../scripts/integration.py) races duplicate submissions, competing approvals and requests against the daily limit.

**Both tests write transfers and expect the initial seed data.** To reproduce them, use a disposable Docker environment with no existing `bankflow4` volume. Run them in this order before interacting with the UI. The commands assume the generated `.env` from this checkout.

```bash
bash start.sh --fresh
python3 -m venv .venv
.venv/bin/python -m pip install playwright
.venv/bin/playwright install chromium
(
  set -e
  set -a
  source .env
  set +a
  python3 scripts/verify.py
  .venv/bin/python scripts/test-ui.py
  python3 scripts/integration.py
)
docker compose -p bankflow4 down
```

Linux hosts may also need Chromium system libraries. The workflow uses Playwright's `--with-deps` option on its disposable runner.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Port 8083 is busy | Stop the other standalone or preview UI before starting this one. |
| Login page never becomes ready | Check container status and logs above. Verify Docker is running and both password values are distinct and nonempty. |
| Session ends unexpectedly | Sign in again after a page reload, 15-minute expiry or API restart. |
| Decision buttons are disabled | Open a pending transfer as Ravi. For a flag, enter 8–240 characters after trimming whitespace. |
| Approval fails after a valid submission | Refresh the ledger. Another approval may have used available funds or the source's daily allowance. The request remains pending. |

## Optional compatibility with Phase 3

Skip this section for a new installation. Both options below assume an existing Phase 3 deployment. Start it with `bash start.sh` in its original directory, then return to this repository.

**Shared preview.** Run `bash preview.sh` to start only the new UI at port 8083. It joins `bankflow3_default` and checks the Phase 3 API on port 8082. Use the Phase 3 passwords. Actions in either UI affect the same ledger. Rerun the preview after restarting Phase 3. To stop only the preview, run `docker compose -p bankflow4ui -f ui-only.yaml down`.

**One-time copy.** Stop the preview first. On the first standalone start, use `bash start.sh --copy` to import accounts, transfers and events from the running Phase 3 database. This requires a target without a transfers table. Existing standalone data takes precedence. The copy has separate credentials and does not synchronize later changes. Use `bash start.sh` thereafter.

Imported high-value requests can display a flag based on their amount. The rapid-activity flag is recorded when a new request is submitted. Historical decisions keep their original events.
