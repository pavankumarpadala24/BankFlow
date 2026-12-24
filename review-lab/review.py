"""Offline screening exercise. All entities, lists and thresholds are fictional."""
import argparse
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

# Simulated evidence from independent sources. Only fixture IDs are allowed.
DOCUMENTS = {"DOC-1": ("PERSON-1", "valid"), "DOC-2": ("PERSON-2", "expired"),
             "DOC-3": ("PERSON-3", "valid")}
REGISTRY = {"FIRM-1": ("active", {"PERSON-1"}), "FIRM-2": ("inactive", {"PERSON-3"})}
WATCHLIST = {"PERSON-3"}
APPLICANTS = {
    "individual": {"person": "PERSON-1", "document": "DOC-1"},
    "expired": {"person": "PERSON-2", "document": "DOC-2"},
    "mismatch": {"person": "PERSON-2", "document": "DOC-1"},
    "business": {"company": "FIRM-1", "owners": [("PERSON-1", "DOC-1")]},
    "unclear": {"company": "FIRM-1", "owners": [("PERSON-3", "DOC-3")]},
    "inactive": {"company": "FIRM-2", "owners": [("PERSON-3", "DOC-3")]},
    "unknown": {"company": "FIRM-9", "owners": []},
}
POLICY = "demo-1"
HIGH_VALUE_PAISE = 10_000_000
MAX_BYTES = 32768


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def event(transfer, applicant):
    """Project one BankFlow transfer into a small, synthetic review event."""
    if not isinstance(transfer, dict) or not isinstance(transfer.get("order"), dict):
        raise ValueError("Expected a transfer with an order")
    result = {"id": transfer.get("id"), "applicant": applicant,
              "paise": transfer["order"].get("amount"), "rapid": transfer.get("rapid")}
    validate(result)
    return result


def validate(e):
    if not isinstance(e, dict) or set(e) != {"id", "applicant", "paise", "rapid"}:
        raise ValueError("Invalid event shape")
    if not isinstance(e["id"], str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", e["id"]):
        raise ValueError("Invalid transfer ID")
    if not isinstance(e["applicant"], str) or e["applicant"] not in APPLICANTS:
        raise ValueError("Use a fictional applicant from the fixture list")
    if type(e["paise"]) is not int or not 1 <= e["paise"] <= 100_000_000:
        raise ValueError("Amount must be an integer in paise within the sandbox range")
    if type(e["rapid"]) is not bool:
        raise ValueError("Expected a boolean rapid flag")


def person_checks(person, document):
    record = DOCUMENTS.get(document)
    if not record or record[0] != person:
        yield "KYC_DOCUMENT_MISMATCH"
    elif record[1] != "valid":
        yield "KYC_DOCUMENT_EXPIRED"
    if person in WATCHLIST:
        yield "MOCK_WATCHLIST_MATCH"


def screen(e):
    validate(e)
    a = APPLICANTS[e["applicant"]]
    reasons = set()
    if "company" in a:
        status, registered = REGISTRY.get(a["company"], ("unknown", set()))
        if status != "active":
            reasons.add("KYB_REGISTRATION_" + status.upper())
        if not a["owners"] or registered != {p for p, _ in a["owners"]}:
            reasons.add("KYB_OWNERSHIP_UNVERIFIED")
        for owner, doc in a["owners"]:
            reasons.update(person_checks(owner, doc))
    else:
        reasons.update(person_checks(a["person"], a["document"]))
    if e["paise"] >= HIGH_VALUE_PAISE:
        reasons.add("AML_HIGH_VALUE")
    if e["rapid"]:
        reasons.add("AML_RAPID_ACTIVITY")
    # This score only orders the manual review queue. It is not a probability.
    priority = sum(20 if r.startswith("AML_") else 40 for r in reasons)
    return {"id": e["id"], "status": "REVIEW" if reasons else "CLEAR",
            "priority": min(priority, 100), "reasons": sorted(reasons), "policy": POLICY}


def connect(path):
    db = sqlite3.connect(path, timeout=5)
    db.execute("""CREATE TABLE IF NOT EXISTS cases (
        id TEXT PRIMARY KEY, request TEXT NOT NULL, result TEXT NOT NULL,
        recorded_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
    return db


def record(db, e):
    result = screen(e)
    request = encode(e)
    with db:
        db.execute("INSERT INTO cases(id,request,result) VALUES (?,?,?) ON CONFLICT(id) DO NOTHING",
                   (e["id"], request, encode(result)))
        previous, saved = db.execute("SELECT request,result FROM cases WHERE id=?", (e["id"],)).fetchone()
        if previous != request:
            raise ValueError("Transfer ID reused with different details")
    return json.loads(saved)


def handle(db, channel, method, properties, body):
    """Acknowledge only after the database commit. Let the connection close on I/O errors."""
    try:
        if len(body) > MAX_BYTES:
            raise ValueError("Oversized event")
        result = record(db, json.loads(body.decode("utf-8")))
    except (ValueError, RecursionError):
        channel.basic_reject(delivery_tag=method.delivery_tag, requeue=False)
        return
    channel.basic_ack(delivery_tag=method.delivery_tag)
    print(encode(result), flush=True)


def fixtures():
    return json.loads(Path(__file__).with_name("events.json").read_text())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=":memory:")
    parser.add_argument("--transfer", type=Path, help="One synthetic BankFlow transfer JSON file")
    parser.add_argument("--applicant", choices=list(APPLICANTS))
    args = parser.parse_args()
    if bool(args.transfer) != bool(args.applicant):
        parser.error("Use --transfer and --applicant together")
    batch = [event(json.loads(args.transfer.read_text()), args.applicant)] if args.transfer else fixtures()
    with closing(connect(args.db)) as db:
        for e in batch:
            print(encode(record(db, e)))


if __name__ == "__main__":
    main()
