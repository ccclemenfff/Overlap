"""Two temporary participants, reviewed cross-topic delivery, and real loopback HTTP.

The model transport in these integration tests is a recorded-shape test double.
They measure publication and consent, not recommendation quality.
"""
from datetime import date, datetime, time, timedelta, timezone
import json
import socket
import threading
from unittest.mock import Mock, patch

from fastapi import HTTPException
import httpx
import uvicorn

from connection_discovery.engine import discover
from connection_discovery.llm_judge import Processor
from connection_discovery.models import ContextView
from connection_discovery.network_review import case_key, units
from privacy_consent.api import create_app

from .support import ProductCase


PEOPLE = {
    "lin": ("plain-language", "我在给展签断句时会把停顿位置记在铅笔本上。",
            "我愿意今天线上在现有改稿时段说一句哪里应当停顿，不另外校稿。"),
    "qiao": ("reading", "我在读展签时会把容易一口气读错的地方圈在橘色便签上。",
             "我愿意今天线上在自己的读书时段回一句哪里读错了，不另外约时间。"),
}


def model_answer(processor, messages):
    """An internal reason carries a canary which must never reach either client."""
    rows = json.loads(messages[-1]["content"])
    answer = {"decision": "propose", "action": "双方各交换一句对展签停顿的观察。",
              "reason": "内部核对标记XYZ"}
    for label in ("a", "b"):
        fact, invitation = rows[label]
        side = {"feasibility": "supported", "unknowns": []}
        for key in ("value", "intent", "burden", "timing"):
            row = fact if key == "value" else invitation
            side[key] = {"assessment": "仅限原话中的一次交流。", "ref": row["ref"], "quote": row["text"]}
        answer[label] = side
    return json.dumps(answer, ensure_ascii=False)


class ReviewedDeliveryTests(ProductCase):
    participant_host = True

    def setUp(self):
        super().setUp()
        self.now = datetime.combine(date.today(), time(12), tzinfo=timezone.utc)
        self.consent.clock = lambda: self.now
        clock = patch("personal_agent.storage.now", side_effect=lambda: self.now.isoformat())
        clock.start()
        self.addCleanup(clock.stop)
        sock = socket.socket()
        self.addCleanup(sock.close)
        sock.bind(("127.0.0.1", 0))
        base = f"http://127.0.0.1:{sock.getsockname()[1]}"
        sock.listen()
        server = uvicorn.Server(uvicorn.Config(create_app(self.consent), log_level="error"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()

        def stop():
            server.should_exit = True
            thread.join(5)
        self.addCleanup(stop)
        self.outsider = next(uid for uid in self.identities if uid not in PEOPLE)
        for name in (*PEOPLE, self.outsider):
            headers = {"Authorization": "Bearer " + self.identities[name][1]}
            self.me[name] = httpx.Client(base_url=base, headers=headers, timeout=5, trust_env=False)
            self.agent[name] = httpx.Client(base_url=base + "/api/personal-agent/", headers=headers,
                                            timeout=5, trust_env=False)
            self.addCleanup(self.me[name].close)
            self.addCleanup(self.agent[name].close)
        self.wording = {}
        self.views = []
        for name, (key, fact, invitation) in PEOPLE.items():
            report = "\n".join(["## 有依据的个人线索", f"- {fact}｜本人明确表达｜私人笔记｜近期",
                                "## 我期待的连接", "**想认识或一起做什么**", invitation])
            draft = self.ok(self.agent[name].post("reports/preview", json={
                "version": 0, "text": report, "read_allowed": True, "use_model": False}))
            self.commit(name, draft)
            profile = self.bind(name, fact, {"role": "perspective", "key": key})
            self.bind(name, invitation, {"scene": "discussion", "channel": "online", "topics": [key],
                                         "window": {"start": str(self.now.date()), "end": str(self.now.date())}})
            path = "/me/items/" + self.item(profile, fact)["id"] + "/preview"
            proposal = self.ok(self.me[name].get(path))
            self.wording[name] = self.ok(self.me[name].put(path, json=proposal))
            self.introduction_fields(name)
            self.views.append(ContextView.model_validate(self.ok(self.agent[name].get("discovery/context-view"))))
        self.processor = Processor(endpoint="http://127.0.0.1:8765/v1", model="scripted-qa")

    def test_rule_baseline_skips_same_action_with_independent_topic_keys(self):
        op, = discover({"as_of": self.now.date(), "contexts": self.views}).opportunities
        self.assertEqual((op.decision, op.reason_code), ("Skip", "no_basis"))
        self.assertEqual(self.discover(), 0)
        self.assertEqual([self.cards(name) for name in PEOPLE], [[], []])

    def candidate(self):
        # The host rehydrates each candidate from its own store; the supplied IDs
        # point to the same units that the single-trigger network index uses.
        (left,), (right,) = [list(units(v, self.now.date())) for v in self.views]
        return {"case_id": case_key(left, right), "peer": right.owner.user_id,
                "evidence_ids": [[u.fact.id, u.invitation.id] for u in (left, right)]}

    def prepare(self):
        from privacy_consent.reviewed import prepare_review
        return prepare_review(self.consent, self.views[0].user_id, self.candidate(), self.processor)

    def consent_to_review(self, rid, owner):
        path = "/me/model-reviews/" + rid
        details = self.ok(self.me[owner].get(path))
        peer = "qiao" if owner == "lin" else "lin"
        for private in (self.identities[peer][0], *PEOPLE[peer][1:]):
            self.assertNotIn(private, json.dumps(details, ensure_ascii=False))
        self.ok(self.me[owner].put(path, json={"scope": details["scope"]}))

    def evaluate(self, send=model_answer):
        from privacy_consent.reviewed import evaluate_review
        rid = self.prepare()
        for name in PEOPLE:
            self.consent_to_review(rid, name)
        return rid, evaluate_review(self.consent, rid, send=send)

    def assert_silent(self):
        self.assertEqual([self.cards(name) for name in PEOPLE], [[], []])

    def test_reviewed_card_discloses_only_approved_wording_and_mutual_contacts(self):
        from privacy_consent.reviewed import publish_review
        rid, result = self.evaluate()
        self.assertEqual(result["status"], "propose")
        self.assert_silent()
        oid = publish_review(self.consent, rid, result["receipt"])
        self.assertEqual(publish_review(self.consent, rid, result["receipt"]), oid)
        self.assertEqual(self.discover(), 0)
        path = "/me/opportunities/" + oid
        self.assertEqual(self.me[self.outsider].get(path).status_code, 404)
        for name, peer in (("lin", "qiao"), ("qiao", "lin")):
            card, = self.cards(name)
            self.assertEqual(card["id"], oid)
            self.assertEqual(card["summary"], self.wording[peer]["text"])
            private = [*PEOPLE[peer][1:], self.identities[peer][0],
                       self.wording[peer]["id"], "内部核对标记XYZ", result["receipt"]]
            for marker in private:
                self.assertNotIn(marker, json.dumps(card, ensure_ascii=False))
        self.accept_both("lin", "qiao", oid)

        grant = self.wording["qiao"]["id"]
        self.assertEqual(self.me["qiao"].delete("/me/grants/" + grant).status_code, 204)
        for name in PEOPLE:
            closed = self.ok(self.me[name].get(path))
            self.assertEqual((closed["state"], set(closed)), ("Revoked", {"id", "state", "your_side"}))
            self.assertEqual(self.me[name].post(path + "/decision", json={"action": "accept"}).status_code, 409)

    def test_model_permission_is_independent_for_each_account(self):
        from privacy_consent.reviewed import evaluate_review
        rid = self.prepare()
        path = "/me/model-reviews/" + rid
        self.assertEqual(self.me[self.outsider].get(path).status_code, 404)
        self.consent_to_review(rid, "lin")
        never_send = Mock(side_effect=AssertionError("review requires both current model grants"))
        with self.assertRaises(ValueError):
            evaluate_review(self.consent, rid, send=never_send)
        never_send.assert_not_called()
        self.assert_silent()

    def test_unsupported_quote_produces_no_signable_receipt(self):
        def fabricated(processor, messages):
            raw = json.loads(model_answer(processor, messages))
            raw["b"]["intent"]["quote"] = "我愿意连续一周做全套校稿。"
            return json.dumps(raw, ensure_ascii=False)
        _, result = self.evaluate(fabricated)
        self.assertEqual(result["status"], "invalid_model_output")
        self.assertIsNone(result.get("receipt"))
        self.assert_silent()

    def test_literal_quotes_cannot_auto_publish_an_invented_commitment(self):
        def overreach(processor, messages):
            raw = json.loads(model_answer(processor, messages))
            raw["action"] = "下周双方为展厅持续校稿七天。"
            return json.dumps(raw, ensure_ascii=False)
        _, result = self.evaluate(overreach)
        # The model can cite both people accurately and still overpromise.
        # The reviewer sees the complete source, declines the proposal and
        # does not submit this receipt for publication.
        self.assertEqual(result["status"], "propose")
        self.assertIn("七天", result["judgment"]["action"])
        self.assertIn("不另外校稿", json.dumps(result["scope"], ensure_ascii=False))
        self.assertEqual(self.discover(), 0)
        self.assert_silent()

    def test_revocation_after_model_review_prevents_publication(self):
        from privacy_consent.reviewed import publish_review
        rid, result = self.evaluate()
        self.assertEqual(result["status"], "propose")
        with self.assertRaises((ValueError, HTTPException)):
            publish_review(self.consent, rid, "0" * 64)
        self.assertEqual(self.me["qiao"].delete("/me/model-reviews/" + rid).status_code, 204)
        with self.assertRaises((ValueError, HTTPException)):
            publish_review(self.consent, rid, result["receipt"])
        self.assert_silent()

    def test_window_closes_before_second_participant_accepts(self):
        from privacy_consent.reviewed import publish_review
        rid, result = self.evaluate()
        oid = publish_review(self.consent, rid, result["receipt"])
        path = "/me/opportunities/" + oid
        first = self.ok(self.me["lin"].post(path + "/decision", json={"action": "accept"}))
        self.assertNotIn("introduction", first)
        self.now += timedelta(days=1)
        self.assertEqual(self.me["qiao"].post(path + "/decision", json={"action": "accept"}).status_code, 409)
        for name in PEOPLE:
            closed = self.ok(self.me[name].get(path))
            self.assertEqual((closed["state"], set(closed)), ("Expired", {"id", "state", "your_side"}))
