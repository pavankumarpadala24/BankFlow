# HTTP API

Base URL for the standalone local app is `http://localhost:8083/api`. Requests with a body use JSON. All routes except login require an Authorization header with the Bearer scheme. Both transfer commands require the header `X-BankFlow: 1`.

| Method | Route | Role | Purpose |
| --- | --- | --- | --- |
| POST | `/login` | Both | Exchange username and password for a 15-minute token |
| GET | `/snapshot` | Both | Retrieve accounts, transfers, events, remaining allowances and thresholds |
| POST | `/transfers` | Maker | Submit a pending request with an Idempotency-Key UUID header |
| POST | `/transfers/{id}/decision` | Checker | Approve or reject a transfer |

## Example request

The amount uses integer paise. The following order represents ₹1,50,000.

```json
{
  "source": 4101,
  "destination": 4102,
  "amount": 15000000,
  "memo": "Vendor payment"
}
```

Supply a fresh UUID in the `Idempotency-Key` header for each new order. If the network response is lost, retry the identical order with the same UUID. The UUID identifies the transfer for the decision call.

## Example decision

```json
{
  "decision": "REJECT",
  "note": "Awaiting invoice verification"
}
```

## Common responses

| Status | Interpretation |
| --- | --- |
| 200 | Request completed or an identical submission was replayed |
| 400 | Invalid order, invalid decision or missing required note |
| 401 | Sign-in failed or a valid bearer token is missing |
| 403 | This role cannot perform the requested action |
| 404 | Unknown account or transfer |
| 409 | Conflicting request ID, finalized transfer, insufficient funds or daily limit exceeded |
