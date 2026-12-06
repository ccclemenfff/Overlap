from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from personal_agent import api as agent
from privacy_consent.api import create_app
from privacy_consent.connections import generate
from privacy_consent.store import Store as ConsentStore
from .cohort import NOW, PEOPLE, contact, report


SCOPES = {
    "read": ("data_access", "import_context", "service"),
    "match": ("matching", "discovery", "service"),
    "preview": ("disclosure", "recommendation", "recommended_peer"),
    "intro": ("disclosure", "introduction", "mutually_accepted_peer"),
}


def fixed_owner(value):
    def owner_dependency():
        return value
    return owner_dependency


class ProductCase(TestCase):
    participant_host = False

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.consent = ConsentStore(Path(tmp.name) / "consent.db", clock=lambda: NOW)
        if not self.participant_host:
            self.personal = agent.Store(Path(tmp.name) / "context.db")
        clock = patch("personal_agent.storage.now", return_value=NOW.isoformat())
        clock.start()
        self.addCleanup(clock.stop)
        self.identities = {uid: self.consent.create_user() for uid in PEOPLE}
        self.me = {}
        self.agent = {}
        privacy = create_app(self.consent)
        for uid, (owner, token) in self.identities.items():
            headers = {"Authorization": f"Bearer {token}"}
            self.me[uid] = TestClient(privacy, headers=headers)
            app = privacy
            if not self.participant_host:
                # Isolated personal-module contract cases use a test owner and DB.
                app = FastAPI()
                app.include_router(agent.router)
                agent.register_errors(app)
                app.dependency_overrides[agent.get_owner] = fixed_owner(owner)
                app.dependency_overrides[agent.get_store] = lambda: self.personal
            self.agent[uid] = TestClient(app, base_url="http://testserver/api/personal-agent/", headers=headers)
            self.addCleanup(self.agent[uid].close)
            self.addCleanup(self.me[uid].close)

    def ok(self, response):
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def profile(self, uid):
        return self.ok(self.agent[uid].get("profile"))

    def commit(self, uid, draft):
        self.assertTrue(draft["changes"])
        return self.ok(self.agent[uid].post("commit", json={
            "draft_id": draft["draft_id"], "selected": [c["item_id"] for c in draft["changes"]]}))

    def import_report(self, uid, **options):
        preview = self.agent[uid].post("reports/preview", json={
            "read_allowed": True, "use_model": False, "version": self.profile(uid)["version"],
            "text": report(uid, **options)})
        return self.commit(uid, self.ok(preview))

    def correct(self, uid, old, new):
        profile = self.profile(uid)
        draft = self.ok(self.agent[uid].post("feedback/preview", json={
            "version": profile["version"], "target_id": self.item(profile, old)["id"], "text": "更正为：" + new}))
        self.assertEqual(self.profile(uid), profile, "反馈预览不应立即改变上下文")
        return self.commit(uid, draft)

    @staticmethod
    def item(profile, text):
        return next(i for i in profile["items"] if i["text"].rstrip("。") == text.rstrip("。"))

    def bind(self, uid, text, binding):
        profile = self.profile(uid)
        item = self.item(profile, text)
        return self.ok(self.agent[uid].put(f"items/{item['id']}/review", json={
            "version": profile["version"], "confirmed": True, "match_allowed": True, "binding": binding}))

    def grant(self, uid, field, use):
        permission, purpose, audience = SCOPES[use]
        return self.ok(self.me[uid].post("/me/grants", json={
            "source": "manual", "field": field, "permission": permission,
            "purpose": purpose, "audience": audience}))["id"]

    def manual(self, uid, field, value, use=None):
        self.grant(uid, field, "read")
        response = self.me[uid].put(f"/me/data/manual/{field}", content=value.encode("utf-8"))
        self.assertEqual(response.status_code, 204, response.text)
        if use:
            return self.grant(uid, field, use)

    def introduction_fields(self, uid):
        self.manual(uid, "display_name", "私有昵称-" + uid)
        return self.manual(uid, "email", contact(uid), "intro")

    def enroll_walk(self, uid, allow_match=True):
        self.manual(uid, "activity", "walking", "match" if allow_match else None)
        self.manual(uid, "invitation", "walking", "match")
        self.manual(uid, "summary", "exchange", "preview")
        return self.introduction_fields(uid)

    def cards(self, uid):
        return self.ok(self.me[uid].get("/me/opportunities"))

    def accept_both(self, left, right, oid):
        path = f"/me/opportunities/{oid}"
        for uid in (left, right):
            self.assertNotIn("introduction", self.ok(self.me[uid].get(path)))
        first = self.ok(self.me[left].post(path + "/decision", json={"action": "accept"}))
        self.assertEqual(first["state"], "Accepted by " + first["your_side"])
        self.assertNotIn("introduction", first)
        self.assertNotIn("introduction", self.ok(self.me[right].get(path)))
        second = self.ok(self.me[right].post(path + "/decision", json={"action": "accept"}))
        self.assertEqual(second["state"], "Mutual Accepted")
        for uid, peer in ((left, right), (right, left)):
            card = self.ok(self.me[uid].get(path))
            self.assertEqual(card["introduction"], {"email": contact(peer)})
            self.assertNotIn("私有昵称", str(card))

    def discover(self):
        return generate(self.consent)
