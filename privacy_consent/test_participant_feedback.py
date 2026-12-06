import json
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from unittest import TestCase

import httpx
from fastapi.testclient import TestClient

from qa.support import ProductCase
from .participant_feedback import summary
from .reevaluation import pending_accounts
from .store import SCHEMA, Store


EMPTY = {"willing": None, "burden": None}


class FeedbackTests(ProductCase):
    participant_host = True

    def setUp(self):
        super().setUp()
        for uid in ("lin", "qiao"):
            self.enroll_walk(uid)
        self.assertEqual(self.discover(), 1)
        self.oid = self.cards("lin")[0]["id"]
        self.card = "/me/opportunities/" + self.oid
        self.path = self.card + "/feedback"

    def test_private_replacement_counts_and_withdrawal(self):
        a, b = self.me["lin"], self.me["qiao"]
        before = [self.cards(uid) for uid in ("lin", "qiao")]
        grants = [self.ok(c.get("/me/grants")) for c in (a, b)]
        work = pending_accounts(self.consent)
        self.assertEqual(self.ok(a.get(self.path)), EMPTY)
        self.assertEqual(self.ok(b.get(self.path)), EMPTY)
        self.assertEqual(self.ok(a.put(self.path, json={"willing": "yes"})), dict(EMPTY, willing="yes"))
        self.assertEqual(self.ok(b.get(self.path)), EMPTY)
        answer = {"willing": "no", "burden": "none"}
        self.assertEqual(self.ok(b.put(self.path, json=answer)), answer)
        self.assertEqual(self.ok(b.put(self.path, json=answer)), answer)
        first = summary(self.consent.path)
        self.assertEqual((first["opportunities"], first["eligible_responses"], first["responses"]), (1, 2, 2))
        self.assertEqual(first["willing"], {"answered": 2, "unanswered": 0, "counts": {"yes": 1, "no": 1, "unsure": 0}})
        self.assertEqual(first["burden"], {"answered": 1, "unanswered": 1, "counts": {"none": 1, "some": 0,
                                                                                     "too_much": 0, "unsure": 0}})
        self.assertEqual(self.ok(a.put(self.path, json={"burden": "unsure"})), dict(EMPTY, burden="unsure"))
        partial = summary(self.consent.path)
        self.assertEqual((partial["willing"]["answered"], partial["willing"]["counts"]["yes"]), (1, 0))
        self.assertEqual((partial["burden"]["answered"], partial["burden"]["counts"]["unsure"]), (2, 1))
        self.assertEqual(before, [self.cards(uid) for uid in ("lin", "qiao")])
        self.assertEqual(grants, [self.ok(c.get("/me/grants")) for c in (a, b)])
        self.assertEqual(pending_accounts(self.consent), work)
        self.assertEqual(a.delete(self.path).status_code, 204)
        self.assertEqual(a.delete(self.path).status_code, 204)
        self.assertEqual(self.ok(b.get(self.path)), answer)
        self.assertEqual(self.ok(b.put(self.path, json=EMPTY)), EMPTY)
        cleared = summary(self.consent.path)
        self.assertEqual(cleared["responses"], 0)
        for question in ("willing", "burden"):
            self.assertEqual((cleared[question]["answered"], cleared[question]["unanswered"]), (0, 2))
            self.assertTrue(all(n == 0 for n in cleared[question]["counts"].values()))

    def test_visible_history_including_after_rejection(self):
        a, b = self.me["lin"], self.me["qiao"]
        self.ok(a.put(self.path, json={"burden": "too_much"}))
        rejected = self.ok(a.post(self.card + "/decision", json={"action": "reject"}))
        self.assertEqual(rejected["state"], "Rejected")
        self.assertEqual(self.ok(a.get(self.path)), dict(EMPTY, burden="too_much"))
        self.assertEqual(self.ok(b.get(self.path)), EMPTY)
        self.assertEqual(self.ok(b.put(self.path, json={"willing": "unsure"})), dict(EMPTY, willing="unsure"))
        self.assertEqual(a.delete(self.path).status_code, 204)
        self.assertEqual(self.ok(a.get(self.card)), rejected)
        self.assertEqual(b.post(self.card + "/decision", json={"action": "accept"}).status_code, 409)

    def test_authentication_membership_and_validation(self):
        a, other = self.me["lin"], self.me["bei"]
        saved = {"willing": "yes", "burden": "some"}
        self.ok(a.put(self.path, json=saved))
        unknown = "/me/opportunities/not-an-opportunity/feedback"
        with TestClient(a.app) as anonymous:
            for method in ("GET", "PUT", "DELETE"):
                kwargs = {"json": saved} if method == "PUT" else {}
                self.assertEqual(anonymous.request(method, self.path, **kwargs).status_code, 401)
                denied = other.request(method, self.path, **kwargs)
                missing = other.request(method, unknown, **kwargs)
                self.assertEqual((denied.status_code, denied.json()), (404, missing.json()))
                self.assertEqual(missing.status_code, 404)
        for body in ({"owner": self.identities["qiao"][0]}, {"burden": "private text"},
                     {"willing": False}, {"willing": "YES"}, {"burden": []}):
            self.assertEqual(a.put(self.path, json=body).status_code, 422)
        response = a.get(self.path)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(self.ok(response), saved)
        self.assertEqual(other.get("/feedback-summary").status_code, 404)

    def test_real_http_and_local_cli_use_same_private_answers(self):
        command = [sys.executable, "-B", "-m", "privacy_consent", "--db", str(self.consent.path)]
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        host = subprocess.Popen([*command, "serve", "--port", str(port)], stdout=subprocess.DEVNULL)
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=5, trust_env=False) as client:
                for _ in range(100):
                    self.assertIsNone(host.poll())
                    try:
                        self.assertEqual(client.get(self.path).status_code, 401)
                        break
                    except httpx.ConnectError:
                        time.sleep(.05)
                else:
                    self.fail("CLI host did not become ready")
                def auth(name):
                    return {"Authorization": "Bearer " + self.identities[name][1]}
                self.assertEqual(client.put(self.path, headers=auth("lin"), json={"willing": "no"}).status_code, 200)
                self.assertEqual(client.get(self.path, headers=auth("qiao")).raise_for_status().json(), EMPTY)
                output = json.loads(subprocess.check_output([*command, "feedback-summary"], text=True))
                self.assertEqual(output, summary(self.consent.path))
                self.assertEqual((output["responses"], output["willing"]["counts"]["no"]), (1, 1))
                self.assertEqual(set(output), {"opportunities", "eligible_responses", "responses", "willing", "burden"})
        finally:
            host.terminate()
            host.wait(timeout=10)


class FeedbackMigrationTests(TestCase):
    def test_legacy_counts_are_read_only_and_additive_upgrade_is_empty(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "legacy.db"
            db = sqlite3.connect(path)
            try:
                db.executescript(SCHEMA)
                empty = summary(path)
                self.assertEqual((empty["opportunities"], empty["eligible_responses"], empty["responses"]), (0, 0, 0))
                self.assertEqual(empty["willing"]["answered"], 0)
                db.executemany("INSERT INTO users VALUES(?,?)", [("one", "hash1"), ("two", "hash2")])
                db.execute("INSERT INTO opportunities VALUES('old','one','two','topic','Expired',NULL,'past')")
                db.commit()
                before = summary(path)
                self.assertEqual((before["opportunities"], before["eligible_responses"], before["responses"]), (1, 2, 0))
                self.assertIsNone(db.execute("SELECT 1 FROM sqlite_schema WHERE name='participant_feedback'").fetchone())
            finally:
                db.close()
            store = Store(path)
            self.assertEqual(summary(store.path), before)
            with store.tx(write=False) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM participant_feedback").fetchone()[0], 0)
                self.assertEqual(db.execute("SELECT state FROM opportunities").fetchone()[0], "Expired")
            missing = path.with_name("missing.db")
            with self.assertRaises(sqlite3.OperationalError):
                summary(missing)
            self.assertFalse(missing.exists())
