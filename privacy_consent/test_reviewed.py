from datetime import date
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Event
from unittest.mock import Mock, patch

from connection_discovery.tests.test_llm_judge import scripted
from qa.cohort import DAY
from qa.support import ProductCase
from . import reviewed


class RunDay(date):
    @classmethod
    def today(cls):
        return date.fromisoformat(DAY)


class IdenticalVector:
    def __matmul__(self, other):
        return 1.0


class ReviewedCardTests(ProductCase):
    participant_host = True

    def setUp(self):
        super().setUp()
        for module in ("connection_discovery.network_review", "connection_discovery.llm_judge"):
            self.enterContext(patch(module + ".date", RunDay))
        self.facts = {"lin": "我在借书条上圈出忘记还书的原因。", "qiao": "我在提醒条上标记看不清的截止日期。"}
        self.previews = {}
        self.grants = {}
        for uid, key in (("lin", "reading"), ("qiao", "plain-language")):
            invite = "我愿意在今天约好的线上试读中，说一句这张提醒条哪里难懂。"
            report = f"## 有依据的个人线索\n- {self.facts[uid]}｜本人明确表达｜私人笔记｜近期\n## 我期待的连接\n**想认识或一起做什么**\n{invite}"
            profile = self.commit(uid, self.ok(self.agent[uid].post("reports/preview", json={
                "version": 0, "read_allowed": True, "text": report})))
            self.bind(uid, self.facts[uid], {"role": "perspective", "key": key})
            self.bind(uid, invite, {"scene": "discussion", "topics": [key], "channel": "online",
                                   "window": {"start": DAY, "end": DAY}})
            path = "/me/items/" + self.item(profile, self.facts[uid])["id"] + "/preview"
            self.previews[uid] = self.ok(self.me[uid].get(path))
            self.grants[uid] = self.ok(self.me[uid].put(path, json=self.previews[uid]))["id"]
        self.trigger = self.identities["lin"][0]
        self.processor = {"endpoint": "http://127.0.0.1:8042/v1", "model": "local-test"}
        ranked = reviewed.shortlist(self.consent, self.trigger, lambda _: IdenticalVector())
        self.hit, = ranked["candidates"]
        self.rid = reviewed.prepare_review(self.consent, self.trigger, self.hit, self.processor)
        self.path = "/me/model-reviews/" + self.rid

    def approve(self, uid):
        scope = self.ok(self.me[uid].get(self.path))
        self.assertIn(self.facts[uid].rstrip("。"), str(scope["evidence"]))
        peer = "qiao" if uid == "lin" else "lin"
        self.assertNotIn(self.facts[peer].rstrip("。"), str(scope))
        self.ok(self.me[uid].put(self.path, json={"scope": scope["scope"]}))

    def test_scopes_claim_and_abstention(self):
        send = Mock(side_effect=lambda proc, msg: json.dumps(scripted(msg, False)))
        self.approve("lin")
        with self.assertRaises(ValueError):
            reviewed.evaluate_review(self.consent, self.rid, send=send)
        send.assert_not_called()
        self.approve("qiao")
        answer = reviewed.evaluate_review(self.consent, self.rid, send=send)
        self.assertEqual(answer["status"], "abstain")
        self.assertIsNone(answer["receipt"])
        self.assertEqual(reviewed.prepare_review(self.consent, self.trigger, self.hit, self.processor), self.rid)
        with self.assertRaises(ValueError):
            reviewed.evaluate_review(self.consent, self.rid, send=send)
        send.assert_called_once()
        self.assertEqual(self.cards("lin"), [])

    def test_publish_only_after_operator_review_and_live_prior_consent(self):
        self.assertEqual(self.discover(), 0)
        for uid in ("lin", "qiao"):
            self.approve(uid)
        result = reviewed.evaluate_review(self.consent, self.rid, send=lambda p,m: json.dumps(scripted(m)))
        self.assertEqual(result["status"], "propose")
        self.assertEqual(self.cards("lin"), [])
        with self.assertRaises(ValueError):
            reviewed.publish_review(self.consent, self.rid, "invented")
        oid = reviewed.publish_review(self.consent, self.rid, result["receipt"])
        self.assertEqual(reviewed.publish_review(self.consent, self.rid, result["receipt"]), oid)
        card, = self.cards("lin")
        self.assertEqual(card["summary"], self.previews["qiao"]["text"])
        self.assertNotIn(result["judgment"]["action"], str(card))
        self.assertNotIn(self.facts["qiao"].rstrip("。"), str(card))
        self.assertEqual(self.me["qiao"].delete(self.path).status_code, 204)
        self.assertEqual(self.cards("lin")[0]["state"], "Revoked")

    def test_revoke_during_request_discards_result(self):
        for uid in ("lin", "qiao"):
            self.approve(uid)
        def send(processor, messages):
            self.assertEqual(self.me["qiao"].delete("/me/grants/" + self.grants["qiao"]).status_code, 204)
            return json.dumps(scripted(messages))
        with self.assertRaises(ValueError):
            reviewed.evaluate_review(self.consent, self.rid, send=send)
        self.assertEqual(self.cards("lin"), [])

    def test_reverse_trigger_and_concurrent_requests_share_a_single_call(self):
        reverse = self.identities["qiao"][0]
        other, = reviewed.shortlist(self.consent, reverse, lambda _: IdenticalVector())["candidates"]
        self.assertEqual(reviewed.prepare_review(self.consent, reverse, other, self.processor), self.rid)
        for uid in ("lin", "qiao"):
            self.approve(uid)
        entered, release = Event(), Event()
        def wait_for_release(processor, messages):
            entered.set()
            self.assertTrue(release.wait(5))
            return json.dumps(scripted(messages, False))
        send = Mock(side_effect=wait_for_release)
        with ThreadPoolExecutor(max_workers=1) as pool:
            first = pool.submit(reviewed.evaluate_review, self.consent, self.rid, send=send)
            try:
                self.assertTrue(entered.wait(5))
                with self.assertRaises(ValueError):
                    reviewed.evaluate_review(self.consent, self.rid, send=send)
            finally:
                release.set()
            self.assertEqual(first.result()["status"], "abstain")
        send.assert_called_once()
