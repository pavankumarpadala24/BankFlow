# BankFlow HTTP API

[Project overview](../README.md) · [Local setup](LOCAL_SETUP.md) · [Architecture](ARCHITECTURE.md)

Base URL for the standalone sandbox is `http://localhost:8083/api`. Send JSON with `Content-Type: application/json` on POST requests. Use the full UUID in API calls. The short `BF-` reference is a display label.

| Method | Path | Access | Result on success |
| --- | --- | --- | --- |
| POST | `/login` | Public | Session with a bearer token |
| GET | `/snapshot` | Either role | Accounts, transfers, events and policy values |
| POST | `/transfers` | Maker | Pending transfer or the existing transfer on an identical retry |
| POST | `/transfers/{id}/decision` | Checker | Finalized transfer |

All four routes return HTTP 200 on success. Protected routes require `Authorization: Bearer <token>`. Both transfer POSTs also require `X-BankFlow: 1`.

## Sign in

Send `username` and `password` to `POST /login`. Use the locally generated password for `maya` or `ravi`. A successful response includes `token`, `username`, `role` (`MAKER` or `CHECKER`) and `expiresAt`. The issued lifetime is 15 minutes.

Run this read-only example from the repository root with Python 3. It uses the generated maker password and prints the snapshot without displaying the token. To read as the checker, change both `maya` and `MAKER_PASSWORD` to `ravi` and `CHECKER_PASSWORD`.

```bash
python3 - <<'PY'
import json
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

api = "http://127.0.0.1:8083/api"
local = build_opener(ProxyHandler({}))
lines = Path(".env").read_text().splitlines()
env = dict(line.split("=", 1) for line in lines if "=" in line)
credentials = {"username": "maya", "password": env["MAKER_PASSWORD"]}
login = Request(api + "/login", data=json.dumps(credentials).encode(),
                headers={"Content-Type": "application/json"})
with local.open(login, timeout=10) as response:
    token = json.load(response)["token"]
snapshot = Request(api + "/snapshot", headers={"Authorization": "Bearer " + token})
with local.open(snapshot, timeout=10) as response:
    print(json.dumps(json.load(response), indent=2))
PY
```

## Read a snapshot

`GET /snapshot` returns the following fields in a single read-only transaction.

| Field | Meaning |
| --- | --- |
| `accounts` | Account ID, name and balance in paise |
| `transfers` | Newest requests first, including the original order, maker, status, creation time, rapid-activity indicator, flags and review note |
| `events` | Newest first, with transfer UUID, actor, action and timestamp. Actions are `SUBMITTED`, `POSTED` and `REJECTED`. |
| `remaining` | Remaining outgoing allowance in paise keyed by account ID |
| `dailyCap`, `highValue` | Daily cap and high-value threshold in paise |

## Submit a transfer

For `POST /transfers`, add `Idempotency-Key: <new UUID>` and use Maya's bearer token. This example requests ₹1,50,000 from Operations to Payroll.

```json
{
  "source": 4101,
  "destination": 4102,
  "amount": 15000000,
  "memo": "Vendor payment"
}
```

Use two different existing account IDs, positive integer paise and a nonblank reference of at most 80 characters. The API rejects fractional amounts and unknown JSON fields. Both source funds and the remaining daily allowance must cover the order.

The returned `id` equals the UUID in the header. A new request has `status` set to `PENDING`. This example includes `High value` in `flags`. No balances change.

**If the response is lost**, retry with the same maker, UUID and order. The API returns the stored transfer in its current state without creating another event. Reusing the UUID with changed order details returns 409. Generate a new UUID for a new payment.

## Review a transfer

Send Ravi's token and the following body to `POST /transfers/{id}/decision`, replacing `{id}` with the transfer UUID.

```json
{
  "decision": "REJECT",
  "note": "Awaiting invoice verification"
}
```

The result is `REJECTED` and balances are unchanged. To post a pending order instead, use `APPROVE`. Approval rechecks funds and limits before posting. Either decision on a flagged order requires a trimmed note of 8–240 characters. Notes on other orders are optional and limited to 240 characters.

A second decision on a finalized order returns 409. If a decision response is lost, check the transfer status and events in a new snapshot before acting again.

## Error handling

| Status | Example | Client action |
| --- | --- | --- |
| 400 | Malformed order, invalid decision or missing review note | Correct the payload and required headers. |
| 401 | Invalid login or missing, expired or invalid token | Sign in again. |
| 403 | Wrong role or self-review | Switch to the appropriate user. |
| 404 | Unknown account or transfer | Check IDs against the latest snapshot. |
| 409 | Changed order under the same UUID, finalized transfer, insufficient funds or exceeded daily cap | Refresh before retrying. Failed funds or allowance checks leave an existing request pending. |

Domain errors include a JSON `message` field. Authentication and framework errors may have an empty or differently shaped body. Check the HTTP status first.

See the [controller](../backend/src/main/java/dev/bankflow/Api.java), [domain rules](../backend/src/main/java/dev/bankflow/Ledger.java) and [executable HTTP checks](../scripts/integration.py).
