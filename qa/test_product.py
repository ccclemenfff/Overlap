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
        event, = events
        self.assertEqual((event["version"], event["item_ids"]), (after["version"], [target]))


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
    participant_host = True

    def test_participant_host_binds_agent_and_consent_identity(self):
        anonymous = TestClient(self.me["lin"].app)
        self.addCleanup(anonymous.close)
        for path in ("/me", "/api/personal-agent/profile"):
            with self.subTest(path=path):
                self.assertEqual(anonymous.get(path).status_code, 401)
        for uid in ("lin", "qiao"):
            owner = self.ok(self.me[uid].get("/me"))["id"]
            view = self.ok(self.agent[uid].get("discovery/context-view"))
            self.assertEqual(view["user_id"], owner)
        self.import_report("lin")
        self.assertTrue(self.profile("lin")["items"])
        self.assertEqual(self.profile("qiao")["items"], [])

    def prepare_collaboration(self):
        for uid in ("lin", "qiao"):
            self.import_report(uid, initial=True)
            self.introduction_fields(uid)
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
        facts = {"lin": [fact("lin", "mix")["detail"], CORRECTED],
                 "qiao": [fact("qiao", fid)["detail"] for fid in ("audio", "words")]}
        wording, grants = {}, {}
        for uid, texts in facts.items():
            wording[uid], grants[uid] = {}, []
            for text in texts:
                item_id = self.item(self.profile(uid), text)["id"]
                path = f"/me/items/{item_id}/preview"
                proposed = self.ok(self.me[uid].get(path))
                self.assertEqual((proposed["purpose"], proposed["audience"]),
                                 ("recommendation", "recommended_peer"))
                self.assertGreater(proposed["revision"], 0)
                self.assertTrue(proposed["text"].strip())
                self.assertNotEqual(proposed["text"], text)
                approved = self.ok(self.me[uid].put(path, json=proposed))
                wording[uid][item_id] = proposed["text"]
                grants[uid].append(approved["id"])
            if uid == "lin":
                self.assertEqual(self.discover(), 0, "乔恺尚未批准匿名预览")
                self.assertEqual([self.cards(who) for who in facts], [[], []])
        self.assertEqual(self.discover(), 1)
        left, = self.cards("lin")
        right, = self.cards("qiao")
        oid = left["id"]
        self.assertEqual(right["id"], oid)
        for uid, peer, card in (("lin", "qiao", left), ("qiao", "lin", right)):
            self.assertCountEqual(card["summary"].split(), wording[peer].values())
            for private_text in facts[peer]:
                self.assertNotIn(private_text.rstrip("。"), str(card))
            explanation = card["explanation"]
            self.assertEqual(explanation["scene"], "collaboration")
            self.assertEqual({e["id"] for e in explanation["own_evidence"]}, set(wording[uid]))
            self.assertLessEqual(explanation["own_window"]["start"], DAY)
            self.assertGreaterEqual(explanation["own_window"]["end"], DAY)
            for key in ("action", "why_now", "disclosure"):
                self.assertTrue(explanation[key].strip())
        self.accept_both("lin", "qiao", oid)
        self.assertEqual(self.me["lin"].delete("/me/grants/" + grants["lin"][0]).status_code, 204)
        for uid in facts:
            detail = self.ok(self.me[uid].get(f"/me/opportunities/{oid}"))
            self.assertEqual(detail["state"], "Revoked")
            self.assertFalse({"summary", "introduction", "explanation"} & detail.keys())
            self.assertEqual(self.cards(uid), [detail])

    def test_missing_report_preview_fails_closed(self):
        self.prepare_collaboration()
        for uid in ("lin", "qiao"):
            self.manual(uid, "summary", "exchange", "preview")
            text = CORRECTED if uid == "lin" else fact("qiao", "audio")["detail"]
            item_id = self.item(self.profile(uid), text)["id"]
            self.ok(self.me[uid].get(f"/me/items/{item_id}/preview"))
        self.discover()
        self.assertEqual([self.cards(uid) for uid in ("lin", "qiao")], [[], []])
        views = [self.ok(self.agent[uid].get("discovery/context-view")) for uid in ("lin", "qiao")]
        with TestClient(discovery_api) as engine:
            ops = self.ok(engine.post("/internal/discovery/v1/evaluate", json={
                "contexts": views, "as_of": DAY}))["opportunities"]
        opportunity, = ops
        self.assertEqual(opportunity["opportunity_type"], "collaboration")
        # A separate generic manual summary cannot authorize disclosure of
        # the report's text. This snapshot contains no field-level excerpts.
        self.assertTrue(all(f.get("preview") is None for v in views for f in v["facts"]))
        self.assertEqual((opportunity["decision"], opportunity["reason_code"]), ("Skip", "no_preview"))
        self.assertFalse(any(opportunity["preview_for"].values()))

    def test_discussion_can_reach_participants_after_approval(self):
        people = ("chen", "rong")
        paths = {}
        proposals = {}
        for uid in people:
            self.import_report(uid)
            if uid == "chen":
                self.bind(uid, "我不希望推荐工作合作伙伴。", {"excluded_scenes": ["collaboration"]})
            view_fact = fact(uid, "voice")
            self.bind(uid, view_fact["detail"], {"role": view_fact["role"], "key": view_fact["key"]})
            invite = next(i for i in PEOPLE[uid]["invitations"] if i["scene"] == "discussion")
            self.bind(uid, invite["detail"], {k: invite[k] for k in ("scene", "topics", "window", "channel")})
            item_id = self.item(self.profile(uid), view_fact["detail"])["id"]
            paths[uid] = f"/me/items/{item_id}/preview"
        views = [self.ok(self.agent[uid].get("discovery/context-view")) for uid in people]
        with TestClient(discovery_api) as engine:
            op, = self.ok(engine.post("/internal/discovery/v1/evaluate", json={
                "contexts": views, "as_of": DAY}))["opportunities"]
        self.assertEqual((op["opportunity_type"], op["reason_code"]), ("discussion", "no_preview"))
        self.assertEqual(self.discover(), 0)
        for uid in people:
            path = paths[uid]
            proposed = self.ok(self.me[uid].get(path))
            self.assertEqual(proposed["text"], "想交流让听众参与公共播报纠错的做法和难点。")
            proposals[uid] = proposed
        for uid in people:
            grant = self.ok(self.me[uid].put(paths[uid], json=proposals[uid]))
            if uid == "chen":
                self.assertEqual(self.discover(), 0)
                self.assertEqual([self.cards(who) for who in people], [[], []])
        self.assertEqual(self.discover(), 1)
        left, = self.cards(people[0])
        right, = self.cards(people[1])
        self.assertEqual(left["id"], right["id"])
        for card, peer in ((left, "rong"), (right, "chen")):
            self.assertEqual(card["explanation"]["scene"], "discussion")
            self.assertEqual(card["summary"], proposals[peer]["text"])
            self.assertNotIn(fact(peer, "voice")["detail"].rstrip("。"), str(card))
        self.assertEqual(self.me["rong"].delete("/me/grants/" + grant["id"]).status_code, 204)
        for uid in people:
            detail = self.ok(self.me[uid].get("/me/opportunities/" + left["id"]))
            self.assertEqual(detail["state"], "Revoked")
            self.assertEqual(set(detail), {"id", "state", "your_side"})
            self.assertEqual(self.cards(uid), [detail])

    def prepare_walk(self):
        self.import_report("chen")
        self.bind("chen", "我不希望推荐工作合作伙伴。", {"excluded_scenes": ["collaboration"]})
        for uid in ("chen", "tao"):
            self.enroll_walk(uid)

    def exclude_walk(self):
        self.import_report("chen", extra=[f"- {EXCLUDE}｜本人明确表达｜本次活动设置｜近期"])
        self.bind("chen", EXCLUDE, {"excluded_topics": ["walking"]})
        view = self.ok(self.agent["chen"].get("discovery/context-view"))
        self.assertIn("walking", view["policy"]["excluded_topics"])

    def test_excluded_pair_never_published(self):
        self.prepare_walk()
        self.exclude_walk()
        self.discover()
        self.assertEqual([self.cards(uid) for uid in ("chen", "tao")], [[], []])

    def test_exclusion_reaches_participant_worker(self):
        # Isolated variant: the first evaluation is a positive control.
        self.prepare_walk()
        self.assertEqual(self.discover(), 1)
        oid = self.cards("chen")[0]["id"]
        self.exclude_walk()
        # A participant read and decision must recheck without another worker run.
        decision = self.me["tao"].post(f"/me/opportunities/{oid}/decision", json={"action": "accept"})
        self.assertEqual(decision.status_code, 409, "新增排除后，首个请求直接接受旧卡也应失败")
        for uid in ("chen", "tao"):
            detail = self.ok(self.me[uid].get(f"/me/opportunities/{oid}"))
            self.assertEqual(detail["state"], "Revoked")
            self.assertFalse({"summary", "introduction", "explanation"} & detail.keys())
            self.assertEqual(self.cards(uid), [detail])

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
            card = self.ok(self.me[uid].get(f"/me/opportunities/{oid}"))
            explanation = card["explanation"]
            self.assertEqual(explanation["scene"], "activity")
            self.assertTrue(any(e["topic"] == "散步" for e in explanation["own_evidence"]))
            for key in ("why_now", "action", "disclosure", "own_window"):
                self.assertTrue(explanation[key])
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
