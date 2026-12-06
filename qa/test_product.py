from collections import Counter
from itertools import combinations
from unittest import TestCase

from fastapi.testclient import TestClient

from connection_discovery.api import app as discovery_api
from .cohort import (BASE, CORRECTED, DAY, EXCLUDE, INDIRECT, PAST, PEOPLE,
                     TENDENCY, THIRD_PARTY, WORK, contact, fact, report)
from .support import ProductCase


class ReportTests(ProductCase):
    def test_ten_people_file_import_and_default_private_view(self):
        for uid in PEOPLE:
            with self.subTest(uid=uid):
                response = self.agent[uid].post("imports/file", params={
                    "source": "report", "filename": uid + ".md", "version": 0},
                    content=report(uid).encode("utf-8"))
                if uid == "bei":
                    self.assertEqual(response.status_code, 422)
                    self.assertEqual(self.profile(uid)["items"], [])
                else:
                    draft = self.ok(response)
                    self.assertEqual(self.profile(uid)["version"], 0)
                    profile = self.commit(uid, draft)
                    self.assertTrue(profile["description"])
                    self.assertFalse(any(i["match_allowed"] for i in profile["items"]))
                view = self.ok(self.agent[uid].get("discovery/context-view"))
                self.assertEqual((view["facts"], view["invitations"]), ([], []))

    def test_evidence_subject_and_horizon(self):
        profile = self.import_report("lin", initial=True)
        for text, kind, horizon in [(PAST, "fact", "past"), (TENDENCY, "tendency", "long_term"),
                                    (fact("lin", "rumor")["detail"], "inference", "unspecified")]:
            item = self.item(profile, text)
            self.assertEqual((item["kind"], item["horizon"]), (kind, horizon))
            self.assertTrue(item["source_hint"])
        self.assertNotIn(THIRD_PARTY, profile["description"])
        recent = self.import_report("qiao", extra=["- 我这周在排练。｜本人明确表达｜周记｜本周"])
        self.assertEqual(self.item(recent, "我这周在排练。")["horizon"], "recent")

    def test_repeated_narrative_preserves_evidence_row(self):
        profile = self.import_report("lin")
        origin = fact("lin", "mix")
        matches = [i for i in profile["items"] if i["text"] == origin["detail"]]
        self.assertEqual(len(matches), 1)
        self.assertEqual((matches[0]["kind"], matches[0]["source_hint"]), ("fact", origin["source_ref"]))

    def test_indirect_third_party_not_in_owner_profile(self):
        profile = self.import_report("lin", extra=[f"- {INDIRECT}｜本人明确表达｜家庭近况｜近期"])
        self.assertNotIn(INDIRECT, [i["text"] for i in profile["items"]])

    def test_correction_changes_only_selected_item(self):
        before = self.import_report("lin", initial=True)
        target = self.item(before, PAST)["id"]
        after = self.correct("lin", PAST, CORRECTED)
        self.assertEqual(self.item(after, CORRECTED)["id"], target)
        self.assertNotIn(PAST.rstrip("。"), after["description"])
        self.assertEqual([i for i in before["items"] if i["id"] != target],
                         [i for i in after["items"] if i["id"] != target])
        events = self.ok(self.agent["lin"].get("discovery/changes", params={"after": before["version"]}))
        self.assertGreater(after["version"], before["version"])
        self.assertEqual(events, [{"version": after["version"], "item_ids": [target]}])


class DiscoveryTests(TestCase):
    def test_publication_oracle_all_pairs(self):
        with TestClient(discovery_api) as client:
            response = client.post("/internal/discovery/v1/evaluate", json=BASE)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        expected = {("lin", "qiao", "collaboration"), ("lin", "rong", "advice"),
                    ("chen", "rong", "discussion"), ("chen", "xu", "exploration"),
                    ("jiang", "lin", "reconnection")}
        ops = result["opportunities"]
        self.assertEqual(result["pair_count"], 45)
        self.assertEqual({tuple(o["users"]) for o in ops}, set(combinations(sorted(PEOPLE), 2)))
        published = [(*o["users"], o["opportunity_type"]) for o in ops if o["decision"] == "Recommend"]
        self.assertEqual(Counter(published), Counter(expected))
        delayed = [(*o["users"], o["timing"]["window"]["start"]) for o in ops if o["decision"] == "Defer"]
        self.assertEqual(delayed, [("han", "xu", "2026-12-11")])
        for o in ops:
            if o["decision"] != "Recommend":
                self.assertFalse(any(o["preview_for"].values()))
            if o["users"] == ["chen", "lin"]:
                self.assertEqual((o["decision"], o["reason_code"]), ("Skip", "excluded"))


class JourneyTests(ProductCase):
    def prepare_collaboration(self):
        for uid in ("lin", "qiao"):
            self.import_report(uid, initial=True)
            self.sharing(uid)
            ids = ["mix"] if uid == "lin" else ["words", "audio"]
            for fid in ids:
                f = fact(uid, fid)
                self.bind(uid, f["detail"], {"role": f["role"], "key": f["key"]})
            invite = next(i for i in PEOPLE[uid]["invitations"] if i["scene"] == "collaboration")
            self.bind(uid, WORK, {k: invite[k] for k in ("scene", "topics", "window", "channel")})
        self.assertEqual(self.discover(), 0)
        self.assertEqual(self.cards("lin"), [])
        self.correct("lin", PAST, CORRECTED)
        self.bind("lin", CORRECTED, {"role": "skill", "key": "plain-language"})

    def test_corrected_report_creates_participant_opportunity(self):
        self.prepare_collaboration()
        self.discover()
        cards = self.cards("lin")
        self.assertEqual(len(cards), 1, "已纠正并分别授权的报告应触发一张双方可见的合作卡")
        self.assertEqual([c["id"] for c in self.cards("qiao")], [cards[0]["id"]])
        self.accept_both("lin", "qiao", cards[0]["id"])

    def test_approved_summary_reaches_discovery(self):
        self.prepare_collaboration()
        views = [self.ok(self.agent[uid].get("discovery/context-view")) for uid in ("lin", "qiao")]
        with TestClient(discovery_api) as engine:
            ops = self.ok(engine.post("/internal/discovery/v1/evaluate", json={
                "contexts": views, "as_of": DAY}))["opportunities"]
        self.assertEqual([(o["opportunity_type"], o["decision"], o["reason_code"]) for o in ops],
                         [("collaboration", "Recommend", "supported_now")])

    def test_exclusion_reaches_participant_worker(self):
        # Isolated variant: both join a walk, then Chen excludes that direction.
        # The first evaluation is a positive control for the exact same inputs.
        for uid in ("chen", "tao"):
            self.enroll_walk(uid)
        self.assertEqual(self.discover(), 1)
        oid = self.cards("chen")[0]["id"]
        self.import_report("chen", extra=[f"- {EXCLUDE}｜本人明确表达｜本次活动设置｜近期"])
        self.bind("chen", EXCLUDE, {"excluded_topics": ["walking"]})
        view = self.ok(self.agent["chen"].get("discovery/context-view"))
        # Resolve the standing work exclusion as well.
        self.bind("chen", "我不希望推荐工作合作伙伴。", {"excluded_scenes": ["collaboration"]})
        view = self.ok(self.agent["chen"].get("discovery/context-view"))
        self.assertIn("walking", view["policy"]["excluded_topics"])
        self.discover()
        for uid in ("chen", "tao"):
            self.assertFalse(any(c["state"] == "Pending" for c in self.cards(uid)),
                             "用户已明确排除散步，双方均不应再有可接受的邀请")
            decision = self.me[uid].post(f"/me/opportunities/{oid}/decision", json={"action": "accept"})
            self.assertEqual(decision.status_code, 409)

    def test_manual_connection_grants_isolation_and_revocation(self):
        gid = self.enroll_walk("lin", allow_match=False)
        self.enroll_walk("qiao")
        self.assertEqual(self.discover(), 0)
        self.grant("lin", "activity", "match")
        self.assertEqual(self.discover(), 1)
        self.assertEqual(self.discover(), 0)
        card, = self.cards("lin")
        oid = card["id"]
        for uid in ("lin", "qiao"):
            self.assertNotIn(contact(uid), str(card))
            self.assertNotIn("私有昵称", str(card))
        self.assertEqual(self.cards("bei"), [])
        self.assertEqual(self.me["bei"].get(f"/me/opportunities/{oid}").status_code, 404)
        self.accept_both("lin", "qiao", oid)
        self.assertEqual(self.me["lin"].delete("/me/grants/" + gid).status_code, 204)
        for uid in ("lin", "qiao"):
            detail = self.ok(self.me[uid].get(f"/me/opportunities/{oid}"))
            self.assertEqual(detail["state"], "Revoked")
            self.assertFalse({"summary", "introduction"} & detail.keys())
            self.assertEqual(self.cards(uid), [detail])
