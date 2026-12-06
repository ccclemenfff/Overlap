"""Participant HTTP contract tests with temporary SQLite and the real discovery engine."""
from concurrent.futures import ThreadPoolExecutor
import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

import httpx

from fastapi.testclient import TestClient

from .api import create_app
from .connections import discover, generate
from .policy import SUMMARIES
from .store import Store


SCOPES = {
    "read": ("data_access", "import_context", "service"),
    "understand": ("data_access", "understand", "service"),
    "match": ("matching", "discovery", "service"),
    "preview": ("disclosure", "recommendation", "recommended_peer"),
    "intro": ("disclosure", "introduction", "mutually_accepted_peer"),
}
RAW = "用户：我近期想学习摄影，这份私人聊天带有专属标记 RAW-PRIVATE。"


class PrivacyTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.now = datetime(2026, 12, 6, tzinfo=timezone.utc)
        self.store = Store(Path(directory.name) / "test.sqlite3", lambda: self.now)
        self.a, self.b = sorted([self.store.create_user(), self.store.create_user()])
        self.c = self.store.create_user()
        self.client = TestClient(create_app(self.store))
        self.addCleanup(self.client.close)
        self.grants = {}

    def http(self, user, method, path, **kwargs):
        response = self.client.request(method, path, headers={"Authorization": "Bearer " + user[1]}, **kwargs)
        self.assertEqual(response.headers["cache-control"], "no-store")
        return response

    def grant(self, user, field, kind, source="manual"):
        perm, purpose, audience = SCOPES[kind]
        response = self.http(user, "POST", "/me/grants", json=dict(
            source=source, field=field, permission=perm, purpose=purpose, audience=audience))
        self.assertEqual(response.status_code, 200, response.text)
        self.grants[user, field, kind] = response.json()["id"]
        return response.json()

    def put(self, user, field, value, source="manual"):
        return self.http(user, "PUT", f"/me/data/{source}/{field}", content=value.encode())

    def seed(self, user, omit=None):
        values = {"activity": ("reading", "match"), "invitation": ("reading", "match"),
                  "summary": ("exchange" if user == self.a else "learn", "preview"),
                  "email": ("a@example.test" if user == self.a else "hidden-b@example.test", "intro"),
                  "phone": ("11111111" if user == self.a else "22222222", "intro")}
        for field, (value, use) in values.items():
            self.grant(user, field, "read")
            self.assertEqual(self.put(user, field, value).status_code, 204)
            if (field, use) != omit and (field != "email" or user == self.a) and (field != "phone" or user == self.b):
                self.grant(user, field, use)

    def open(self):
        self.seed(self.a)
        self.seed(self.b)
        self.assertEqual(generate(self.store), 1)
        self.oid = self.http(self.a, "GET", "/me/opportunities").json()[0]["id"]
        self.path = "/me/opportunities/" + self.oid

    def decision(self, user, action):
        return self.http(user, "POST", self.path + "/decision", json={"action": action})

    def check_views(self, state):
        for user, side, summary, contact in [(self.a, "A", "learn", {"phone": "22222222"}),
                                              (self.b, "B", "exchange", {"email": "a@example.test"})]:
            expected = {"id": self.oid, "your_side": side, "state": state}
            if state in {"Pending", "Accepted by A", "Accepted by B", "Mutual Accepted"}:
                expected["summary"] = SUMMARIES[summary]
                expected["explanation"] = {
                    "scene": "activity", "action": "利用双方已有的活动计划结伴参加",
                    "own_evidence": [{"id": "activity", "role": "activity", "topic": "阅读"}],
                    "own_window": {"start": "2026-12-06", "end": "2026-12-13"},
                    "why_now": "双方确认的邀请均在有效期内。",
                    "disclosure": "对方仅可看到你批准的预览。双方接受后才展示已授权的介绍字段。"}
            if state == "Mutual Accepted":
                expected["introduction"] = contact
            self.assertEqual(self.http(user, "GET", self.path).json(), expected)
            self.assertEqual(self.http(user, "GET", "/me/opportunities").json(), [expected])

    def revoke(self, user, field, kind):
        response = self.http(user, "DELETE", "/me/grants/" + self.grants[user, field, kind])
        self.assertEqual(response.status_code, 204)

    def test_import_understanding_and_raw_isolation(self):
        self.assertEqual(self.put(self.a, "raw", RAW, "conversation").status_code, 403)
        self.grant(self.a, "raw", "understand", "conversation")
        self.assertEqual(self.put(self.a, "raw", RAW, "conversation").status_code, 403)
        self.grant(self.a, "raw", "read", "conversation")
        self.assertEqual(self.put(self.a, "raw", RAW, "conversation").status_code, 204)
        path = "/me/understanding/conversation"
        self.assertEqual(self.http(self.a, "GET", path).json()["kinds"], {"fact": 1})
        self.assertEqual(self.http(self.b, "GET", path).status_code, 403)
        self.revoke(self.a, "raw", "understand")
        self.assertEqual(self.http(self.a, "GET", path).status_code, 403)
        self.open()
        self.decision(self.a, "accept")
        self.decision(self.b, "accept")
        self.check_views("Mutual Accepted")
        self.revoke(self.a, "raw", "read")
        with self.store.tx() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM data WHERE source='conversation'").fetchone())
        self.check_views("Mutual Accepted")  # unrelated permission

    def test_scope_registry_denies_broad_or_mislabelled_grants(self):
        for source, field, kind in [("conversation", "raw", "intro"), ("report", "text", "preview"),
                                    ("conversation", "raw", "match"), ("manual", "email", "preview"),
                                    ("manual", "*", "read"), ("manual", "summary", "match")]:
            perm, purpose, audience = SCOPES[kind]
            result = self.http(self.a, "POST", "/me/grants", json=dict(source=source, field=field,
                               permission=perm, purpose=purpose, audience=audience))
            self.assertEqual(result.status_code, 422)
        self.grant(self.a, "summary", "preview")
        self.assertEqual(self.put(self.a, "summary", "learn").status_code, 403)
        self.grant(self.a, "summary", "read")
        for value in (RAW, "personal@example.test", "private call 12345678"):
            r = self.put(self.a, "summary", value)
            self.assertEqual(r.status_code, 422)
            self.assertNotIn(value, r.text)

    def test_independent_matching_preview_and_explicit_intent(self):
        self.seed(self.a, omit=("activity", "match"))
        self.seed(self.b, omit=("summary", "preview"))
        self.assertEqual(generate(self.store), 0)
        self.grant(self.b, "summary", "preview")
        self.assertEqual(generate(self.store), 0)
        self.grant(self.a, "activity", "match")
        self.put(self.b, "invitation", "walking")
        self.assertEqual(generate(self.store), 0)
        self.put(self.b, "invitation", "reading")
        with patch("privacy_consent.connections.discover", wraps=discover) as engine:
            self.assertEqual(generate(self.store), 1)
            payload = str(engine.call_args)
            for secret in ("example.test", "11111111", "22222222", RAW):
                self.assertNotIn(secret, payload)

    def test_accept_a_first_and_frozen_asymmetric_disclosure(self):
        self.open()
        self.check_views("Pending")
        self.assertNotIn("introduction", self.decision(self.a, "accept").json())
        self.check_views("Accepted by A")
        self.decision(self.a, "accept")
        self.check_views("Accepted by A")
        self.grant(self.b, "email", "intro")  # not in the offered scope
        self.assertEqual(self.decision(self.b, "accept").json()["introduction"], {"email": "a@example.test"})
        self.check_views("Mutual Accepted")

    def test_accept_b_first(self):
        self.open()
        self.assertNotIn("introduction", self.decision(self.b, "accept").json())
        self.check_views("Accepted by B")
        self.assertEqual(self.decision(self.a, "accept").json()["introduction"], {"phone": "22222222"})
        self.check_views("Mutual Accepted")

    def test_defer_requires_deferrer_to_resume_and_resets_votes(self):
        self.open()
        self.decision(self.b, "accept")
        self.decision(self.a, "defer")
        self.check_views("Deferred")
        self.assertEqual(generate(self.store), 0)
        for user, action in [(self.b, "accept"), (self.a, "accept"), (self.b, "resume")]:
            self.assertEqual(self.decision(user, action).status_code, 409)
        self.decision(self.a, "resume")
        self.check_views("Pending")
        self.decision(self.a, "accept")
        self.check_views("Accepted by A")

    def test_rejected_opportunity_cannot_reopen(self):
        self.open()
        self.decision(self.a, "accept")
        self.decision(self.b, "reject")
        self.check_views("Rejected")
        self.assertEqual(generate(self.store), 0)
        for user in (self.a, self.b):
            self.assertEqual(self.decision(user, "accept").status_code, 409)

    def test_expiration_at_boundary(self):
        self.open()
        self.decision(self.a, "accept")
        self.now += timedelta(days=7)
        self.assertEqual(self.decision(self.b, "accept").status_code, 409)
        self.check_views("Expired")
        self.assertEqual(generate(self.store), 0)

    def test_matching_revocation_regrant_and_restart(self):
        self.open()
        self.decision(self.a, "accept")
        previous = self.grants[self.b, "activity", "match"]
        self.revoke(self.b, "activity", "match")
        fresh = self.grant(self.b, "activity", "match")
        self.assertNotEqual(fresh["id"], previous)
        history = self.http(self.b, "GET", "/me/grants").json()
        old = next(r for r in history if r["id"] == previous)
        self.assertEqual((old["status"], old["revoked_at"]), ("revoked", self.now.isoformat()))
        self.store = Store(self.store.path, lambda: self.now)
        self.client.close()
        self.client = TestClient(create_app(self.store))
        self.addCleanup(self.client.close)
        self.check_views("Revoked")
        self.assertEqual(self.decision(self.b, "accept").status_code, 409)
        self.assertEqual(generate(self.store), 0)

    def test_mutual_disclosure_revoked(self):
        self.open()
        self.decision(self.a, "accept")
        self.decision(self.b, "accept")
        self.revoke(self.b, "phone", "intro")
        self.check_views("Revoked")

    def test_read_revoked_during_deferral(self):
        self.open()
        self.decision(self.a, "defer")
        self.revoke(self.a, "summary", "read")
        self.check_views("Revoked")
        self.assertEqual(self.decision(self.a, "resume").status_code, 409)

    def test_content_change_invalidates_existing_offer(self):
        self.open()
        self.decision(self.a, "accept")
        self.assertEqual(self.put(self.b, "phone", "33333333").status_code, 204)
        self.check_views("Revoked")

    def test_connection_consent_can_be_withdrawn(self):
        self.open()
        self.decision(self.a, "accept")
        self.decision(self.b, "accept")
        self.decision(self.a, "revoke")
        self.check_views("Revoked")

    def test_owner_and_participant_access(self):
        self.open()
        self.assertEqual(self.client.get(self.path).status_code, 401)
        self.assertEqual(self.client.get("/me", headers={"Authorization": "Bearer " + self.a[0]}).status_code, 401)
        self.assertEqual(self.http(self.c, "GET", "/me/opportunities").json(), [])
        self.assertEqual(self.http(self.c, "GET", "/me/grants").json(), [])
        self.assertEqual(self.http(self.c, "GET", self.path).json(),
                         self.http(self.c, "GET", "/me/opportunities/absent").json())
        self.assertEqual(self.http(self.c, "GET", self.path).status_code, 404)
        self.assertEqual(self.decision(self.c, "accept").status_code, 404)
        grant = self.grants[self.a, "email", "intro"]
        self.assertEqual(self.http(self.b, "DELETE", "/me/grants/" + grant).status_code, 404)
        self.assertEqual(self.http(self.b, "GET", "/users/" + self.a[0]).status_code, 404)
        self.assertEqual(self.http(self.b, "POST", self.path + "/decision",
                                  json={"action": "accept", "owner": self.a[0]}).status_code, 422)
        self.check_views("Pending")

    def test_competing_accept_and_revoke(self):
        self.open()
        self.decision(self.a, "accept")
        barrier = Barrier(2)

        def accept():
            barrier.wait()
            return self.decision(self.b, "accept")

        def withdraw():
            barrier.wait()
            self.revoke(self.a, "email", "intro")

        with ThreadPoolExecutor(max_workers=2) as pool:
            response, revoked = pool.submit(accept), pool.submit(withdraw)
            revoked.result()
            self.assertIn(response.result().status_code, (200, 409))
        self.check_views("Revoked")
        self.assertEqual(self.decision(self.b, "accept").status_code, 409)

    def test_concurrent_confirmations(self):
        self.open()
        barrier = Barrier(2)

        def confirm(user):
            barrier.wait()
            return self.decision(user, "accept").json()

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(confirm, (self.a, self.b)))
        self.assertEqual(sum("introduction" in r for r in responses), 1)
        self.check_views("Mutual Accepted")

    def test_streaming_import_loses_its_original_grant(self):
        grant = self.grant(self.a, "raw", "read", "conversation")
        headers = {"Authorization": "Bearer " + self.a[1]}

        async def simulate():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(self.store)),
                                         base_url="http://testserver", headers=headers) as client:
                async def body():
                    yield b"private "
                    revoke = await client.delete("/me/grants/" + grant["id"])
                    self.assertEqual(revoke.status_code, 204)
                    new_grant = {k: grant[k] for k in ("source", "field", "permission", "purpose", "audience")}
                    self.assertEqual((await client.post("/me/grants", json=new_grant)).status_code, 200)
                    yield b"context"
                return await client.put("/me/data/conversation/raw", content=body())
        self.assertEqual(asyncio.run(simulate()).status_code, 409)
        with self.store.tx() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM data WHERE source='conversation'").fetchone())

    def test_summary_revocation_while_pending(self):
        self.open()
        self.revoke(self.b, "summary", "preview")
        self.check_views("Revoked")
        self.assertEqual(self.decision(self.a, "accept").status_code, 409)


if __name__ == "__main__":
    unittest.main()
