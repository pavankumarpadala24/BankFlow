import json
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

import review as r


class Screening(TestCase):
    def setUp(self):
        self.e = r.fixtures()[0]
        self.db = r.connect(":memory:")
        self.addCleanup(self.db.close)
        self.channel = Mock()

    def send(self, payload):
        r.handle(self.db, self.channel, SimpleNamespace(delivery_tag=9), None, payload)

    def test_batch(self):
        self.assertEqual([r.screen(e)["status"] for e in r.fixtures()],
                         ["CLEAR", "REVIEW", "REVIEW", "REVIEW", "REVIEW", "CLEAR"])

    def test_person_documents(self):
        for a, expected in [("expired", "KYC_DOCUMENT_EXPIRED"), ("mismatch", "KYC_DOCUMENT_MISMATCH")]:
            self.assertEqual(r.screen(dict(self.e, applicant=a))["reasons"], [expected])

    def test_owner_review(self):
        self.assertEqual(r.screen(dict(self.e, applicant="unclear"))["reasons"],
                         ["KYB_OWNERSHIP_UNVERIFIED", "MOCK_WATCHLIST_MATCH"])

    def test_unknown_registry(self):
        self.assertIn("KYB_REGISTRATION_UNKNOWN", r.screen(dict(self.e, applicant="unknown"))["reasons"])

    def test_max_priority(self):
        result = r.screen(r.fixtures()[4])
        self.assertIn("KYB_REGISTRATION_INACTIVE", result["reasons"])
        self.assertEqual(result["priority"], 100)

    def test_amount_boundary(self):
        self.assertEqual(r.screen(dict(self.e, paise=9_999_999))["status"], "CLEAR")
        self.assertEqual(r.screen(dict(self.e, paise=10_000_000))["reasons"], ["AML_HIGH_VALUE"])

    def test_rapid_flag(self):
        self.assertEqual(r.screen(dict(self.e, rapid=True))["reasons"], ["AML_RAPID_ACTIVITY"])

    def test_invalid_input(self):
        for change in [dict(rapid=1), dict(paise=True), dict(paise=2.5), dict(paise=0),
                       dict(paise=100_000_001), dict(id=""), dict(applicant="external"), dict(extra="x")]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                r.screen(dict(self.e, **change))

    def test_bankflow_projection(self):
        src = json.loads(Path(__file__).with_name("transfer.json").read_text())
        projected = r.event(src, "business")
        self.assertNotIn("memo", r.encode(projected))
        self.assertEqual(r.screen(projected)["reasons"], ["AML_HIGH_VALUE"])

    def test_replay_after_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = r.connect(Path(tmp)/"test.db")
            result = r.record(db, self.e)
            db.close()
            db = r.connect(Path(tmp)/"test.db")
            try:
                self.assertEqual(result, r.record(db, self.e))
                self.assertEqual(db.execute("select count(*) from cases").fetchone()[0], 1)
            finally:
                db.close()

    def test_conflicting_retry(self):
        r.record(self.db, self.e)
        self.send(r.encode(dict(self.e, paise=55)).encode())
        self.channel.basic_reject.assert_called_once_with(delivery_tag=9, requeue=False)
        self.channel.basic_ack.assert_not_called()
        self.assertEqual(r.record(self.db, self.e), r.screen(self.e))

    def test_invalid_payloads(self):
        for payload in [b'{', b'[]', b'\xff', b'x' * (r.MAX_BYTES + 1)]:
            self.send(payload)
        self.assertEqual(self.channel.basic_reject.call_count, 4)
        self.channel.basic_ack.assert_not_called()

    def test_ack_after_commit(self):
        def check(delivery_tag):
            self.assertFalse(self.db.in_transaction)
            self.assertEqual(self.db.execute("select count(*) from cases").fetchone()[0], 1)
        self.channel.basic_ack.side_effect = check
        self.send(r.encode(self.e).encode())
        self.channel.basic_ack.assert_called_once_with(delivery_tag=9)

    def test_failed_write_is_unacknowledged(self):
        self.db.execute("PRAGMA query_only=1")
        with self.assertRaises(sqlite3.OperationalError):
            self.send(r.encode(self.e).encode())
        self.channel.basic_ack.assert_not_called()
        self.channel.basic_reject.assert_not_called()
