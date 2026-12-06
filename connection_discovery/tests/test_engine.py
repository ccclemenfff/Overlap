from copy import deepcopy
from datetime import date
from itertools import combinations
import json
from pathlib import Path
import unittest

from pydantic import ValidationError

from connection_discovery import discover


FIXTURE = Path(__file__).resolve().parents[1] / "examples" / "cohort.json"
TODAY = "2026-12-06"
BASE = json.loads(FIXTURE.read_text(encoding="utf-8"))
PEOPLE = {p["user_id"]: p for p in BASE["contexts"]}


def people(*ids):
    return [deepcopy(PEOPLE[uid]) for uid in ids]


def run(*profiles, today=TODAY):
    return discover({"as_of": today, "contexts": list(profiles)}).opportunities


def one(a, b, today=TODAY):
    result, = run(a, b, today=today)
    return result


class DiscoveryTests(unittest.TestCase):
    def test_every_pair_against_oracle(self):
        expected = {
            ("chen", "rong"): ("discussion", "Recommend"),
            ("chen", "xu"): ("exploration", "Recommend"),
            ("jiang", "lin"): ("reconnection", "Recommend"),
            ("lin", "qiao"): ("collaboration", "Recommend"),
            ("lin", "rong"): ("advice", "Recommend"),
            ("han", "xu"): ("activity", "Defer"),
            ("chen", "lin"): ("collaboration", "Skip"),
            ("lin", "tao"): ("interest_only", "Skip"),
        }
        result = discover(BASE)
        self.assertEqual(result.pair_count, 45)
        actual = [(o.users, o.opportunity_type, o.decision) for o in result.opportunities]
        self.assertEqual(actual, [(p, *expected.get(p, ("undetermined", "Skip")))
                                  for p in combinations(sorted(PEOPLE), 2)])

    def test_exclusion_overrides_complete_case_and_pause(self):
        a, b = people("lin", "qiao")
        self.assertEqual(one(a, b).decision, "Recommend")
        a["policy"]["excluded_scenes"] = ["collaboration"]
        for pause in [None, "2026-12-10"]:
            b["policy"]["pause_new_through"] = pause
            result = one(a, b)
            self.assertEqual((result.decision, result.reason_code), ("Skip", "excluded"))
            self.assertFalse(any(result.preview_for.values()))

    def test_pause_defer_then_reassess_inclusive_boundary(self):
        a, b = people("lin", "qiao")
        b["policy"]["pause_new_through"] = "2026-12-10"
        for day, decision in [("06", "Defer"), ("10", "Defer"), ("11", "Recommend"), ("21", "Skip")]:
            o = one(a, b, "2026-12-" + day)
            self.assertEqual(o.decision, decision)
            if decision == "Defer":
                self.assertEqual(o.timing.window.start, date(2026, 12, 11))
                self.assertFalse(any(o.preview_for.values()))

    def test_unconfirmed_guess_is_inert(self):
        a, b = people("lin", "qiao")
        before = one(a, b)
        a["facts"] = [f for f in a["facts"] if f["id"] != "rumor"]
        self.assertEqual(one(a, b), before)

    def test_temporary_pause_without_guessing_a_return_date(self):
        a, b = people("lin", "qiao")
        b["policy"]["pause_new_until_resume"] = True
        o = one(a, b)
        self.assertEqual((o.decision, o.reason_code, o.timing.window), ("Defer", "await_resume", None))
        self.assertFalse(any(o.preview_for.values()))
        self.assertEqual(one(a, b, "2026-12-21").decision, "Skip")

    def test_real_new_goal_unlocks_an_exchange(self):
        a, b = people("lin", "tao")
        self.assertEqual(one(a, b).reason_code, "interest_only")
        b["facts"].append({**b["facts"][0], "id": "card", "key": "field-log", "role": "peer_goal",
                           "source_ref": "tao.card.review", "confirmed_on": TODAY,
                           "detail": "已制出一页水鸟记录卡，实际缺少一次交叉校读。",
                           "preview": "有一页水鸟记录卡想和另一位记录者互校。"})
        o = one(a, b)
        self.assertEqual((o.decision, o.opportunity_type), ("Recommend", "peer_exchange"))
        self.assertIn("tao.card.review", [r.source_ref for r in o.evidence])
        b["facts"][-1]["confirmed"] = False
        self.assertEqual(one(a, b).reason_code, "interest_only")

    def test_cross_domain_requires_transfer_evidence_and_both_intents(self):
        a, b = people("lin", "rong")
        o = one(a, b)
        self.assertNotEqual(a["facts"][2]["key"], b["facts"][0]["key"])
        self.assertEqual(o.decision, "Recommend")
        self.assertIn("盲听", o.value)
        self.assertNotEqual(o.reasons["lin"], o.reasons["rong"])
        b["facts"][0]["method"] = None
        self.assertEqual(one(a, b).reason_code, "no_basis")
        b = people("rong")[0]
        b["invitations"][0]["topics"] = ["another-project"]
        self.assertEqual(one(a, b).reason_code, "missing_intent")

    def test_excluded_topic_on_either_side_of_bridge(self):
        for topic in ["blind-playback", "museum-wayfinding", "radio-drama"]:
            a, b = people("lin", "rong")
            a["policy"]["excluded_topics"] = [topic]
            self.assertEqual(one(a, b).reason_code, "excluded")

    def test_bilateral_history_and_fresh_occasion(self):
        a, b = people("lin", "jiang")
        self.assertEqual(one(a, b).decision, "Recommend")
        self.assertEqual(one(a, b, "2026-12-15").reason_code, "no_basis")
        b["facts"] = [f for f in b["facts"] if f["role"] != "known"]
        self.assertEqual(one(a, b).reason_code, "no_basis")

    def test_privacy_revocation_and_preview_isolation(self):
        a, b = people("lin", "qiao")
        a["facts"][0]["detail"] = "PRIVATE_DETAIL_SENTINEL"
        o = one(a, b)
        self.assertIn("PRIVATE_DETAIL_SENTINEL", o.reasons["qiao"])
        self.assertNotIn("PRIVATE_DETAIL_SENTINEL", str(o.preview_for))
        self.assertEqual(o.preview_for["qiao"], [f["preview"] for f in a["facts"][:2]])
        for f in a["facts"]:
            f["preview"] = None
        o = one(a, b)
        self.assertEqual(o.reason_code, "no_preview")
        self.assertFalse(any(o.preview_for.values()))
        for field in ["confirmed", "read", "match"]:
            a = people("lin")[0]
            a["facts"][0][field] = False
            self.assertEqual(one(a, b).reason_code, "no_basis")
        for field in ["confirmed", "read", "match"]:
            a = people("lin")[0]
            a["invitations"][0][field] = False
            self.assertEqual(one(a, b).reason_code, "missing_intent")

    def test_blocked_or_disabled_prevents_even_internal_inference(self):
        a, b = people("lin", "qiao")
        a["policy"]["blocked_users"] = ["qiao"]
        self.assertEqual(one(a, b).reason_code, "blocked_user")
        b["policy"]["enabled"] = False
        o = one(a, b)
        self.assertEqual(o.reason_code, "disabled")
        self.assertEqual(o.intersection, [])
        self.assertTrue(all(r.role == "policy" for r in o.evidence))

    def test_time_channel_and_multiple_windows(self):
        a, b = people("lin", "qiao")
        first = b["invitations"][0]
        first["channel"] = "elsewhere"
        self.assertEqual(one(a, b).reason_code, "incompatible_channel")
        b["invitations"].append({**first, "id": "alt", "channel": "remote",
                                 "window": {"start": "2026-12-13", "end": "2026-12-19"}})
        self.assertEqual(one(a, b).decision, "Defer")
        a["facts"][0]["expires"] = "2026-12-12"
        self.assertEqual(one(a, b).reason_code, "no_live_window")
        self.assertEqual(one(a, b, "2026-12-13").reason_code, "no_basis")

    def test_reordering_and_multiple_opportunities(self):
        a, b = people("lin", "qiao")
        c, d = people("rong", "chen")
        for p, donor in [(a, c), (b, d)]:
            p["facts"].append(next(f for f in donor["facts"] if f["role"] == "perspective"))
            p["invitations"].append(next(i for i in donor["invitations"] if i["scene"] == "discussion"))
        b["policy"]["excluded_scenes"] = ["discussion"]
        reference = run(a, b)
        self.assertEqual([r.decision for r in reference], ["Recommend", "Skip"])
        self.assertEqual(len({r.opportunity_id for r in reference}), 2)
        a["facts"].reverse()
        b["invitations"].reverse()
        self.assertEqual(run(b, a), reference)

    def test_future_confirmation_and_expired_or_missing_intent(self):
        a, b = people("lin", "qiao")
        a["facts"][0]["confirmed_on"] = "2026-12-07"
        self.assertEqual(one(a, b).reason_code, "no_basis")
        a = people("lin")[0]
        b["invitations"][0]["confirmed_on"] = "2026-12-07"
        self.assertEqual(one(a, b).reason_code, "missing_intent")

    def test_repeated_anecdote_does_not_create_another_card(self):
        a, b = people("lin", "rong")
        original = one(a, b)
        b["facts"].append({**b["facts"][0], "id": "second-example"})
        self.assertEqual(one(a, b).opportunity_id, original.opportunity_id)

    def test_capability_does_not_imply_an_offer(self):
        a, b = people("lin", "rong")
        b["facts"][0]["role"] = "skill"
        self.assertEqual(one(a, b).reason_code, "no_basis")

    def test_same_domain_cannot_override_conflicting_requested_method(self):
        a, b = people("lin", "rong")
        b["facts"][0].update(key="museum-wayfinding", method="transcript-review")
        self.assertEqual(one(a, b).reason_code, "no_basis")

    def test_reject_invalid_and_raw_input(self):
        a, b = people("lin", "qiao")
        with self.assertRaises(ValidationError):
            run(a)
        with self.assertRaises(ValidationError):
            run(a, a)
        for key, value in [("raw_chat", "private"), ("policy", {"enabled": True})]:
            with self.assertRaises(ValidationError):
                run({**a, key: value}, b)
        a["facts"].append(a["facts"][0])
        with self.assertRaises(ValidationError):
            run(a, b)
