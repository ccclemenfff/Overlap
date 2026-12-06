from collections import Counter
from copy import deepcopy
from datetime import date
import json
from pathlib import Path
import unittest

from connection_discovery.examples.report_corpus import replay as corpus
from connection_discovery.models import ContextView, DiscoveryRequest
from connection_discovery.shadow import ShadowIndex, compare

FIXTURE = Path(__file__).resolve().parents[1] / "examples" / "cohort.json"
REQUEST = DiscoveryRequest.model_validate_json(FIXTURE.read_bytes())
VIEWS = {v.user_id: v for v in REQUEST.contexts}


def build(*views, day=REQUEST.as_of):
    return ShadowIndex(DiscoveryRequest(as_of=day, contexts=list(views)))


class CountingBucket:
    """Reject full bucket iteration or slicing, and measure every physical row read."""

    def __init__(self, rows):
        self.rows = rows
        self.reads = 0

    def __len__(self):
        return len(self.rows)

    def __iter__(self):
        raise AssertionError("hot bucket materialized")

    def __getitem__(self, position):
        if not isinstance(position, int):
            raise AssertionError("bucket slice")
        self.reads += 1
        return self.rows[position]


class ShadowTests(unittest.TestCase):
    def test_oracle_from_both_ends_and_tight_budget_reports_misses(self):
        idx = ShadowIndex(REQUEST)
        report = compare(REQUEST, idx, {})
        self.assertEqual(report["baseline_decisions"], {"Recommend": 5, "Defer": 1})
        self.assertEqual(report["shadow_decisions"], report["baseline_decisions"])
        self.assertEqual((report["missed"], report["unexpected"]), ([], []))
        self.assertTrue(all(not r["missed_from_this_trigger"] for r in report["per_trigger"]))
        self.assertLess(report["shadow_unique_pairs"], 45)
        zero = compare(REQUEST, idx, {"rows": 0})
        self.assertEqual((zero["rows_scanned"], zero["pair_evaluations"], len(zero["missed"])), (0, 0, 6))

    def test_one_change_or_arrival_does_not_require_naming_peer(self):
        idx = build(VIEWS["rong"], VIEWS["bei"])
        trigger = VIEWS["lin"].model_copy(update={"user_id": "arriving", "version": "v2"})
        recalled = idx.recall(trigger)
        self.assertEqual(list(recalled.candidates), ["rong"])
        hit, = recalled.candidates["rong"]
        self.assertEqual((hit.route, hit.trigger_fact, hit.peer_fact), ("method", "route", "play"))
        self.assertEqual([o.decision for o in idx.evaluate(trigger, recalled)], ["Recommend"])
        self.assertNotIn("arriving", idx.people)
        # A replacement without the operative evidence must not consult its old snapshot.
        index_with_old = ShadowIndex(REQUEST)
        removed = VIEWS["lin"].model_copy(update={"version": "v2", "facts": []})
        self.assertFalse(index_with_old.recall(removed).candidates)

    def test_only_eligible_rows_and_allowed_routes_enter_recall(self):
        idx = ShadowIndex(REQUEST)
        lin = VIEWS["lin"]
        self.assertNotIn("chen", idx.recall(lin).candidates)  # working together excluded
        self.assertNotIn("tao", idx.recall(lin).candidates)   # birding alone
        self.assertFalse(idx.people["yun"].facts)             # unconfirmed claim
        for patch in [{"confirmed": False}, {"read": False}, {"match": False},
                      {"expires": date(2026, 12, 5)}, {"confirmed_on": date(2026, 12, 7)}]:
            peer = deepcopy(VIEWS["rong"])
            peer.facts[0] = peer.facts[0].model_copy(update=patch)
            self.assertFalse(build(lin, peer).recall(lin).candidates)
        for patch in [{"blocked_users": ["lin"]}, {"excluded_topics": ["museum-wayfinding"]},
                      {"excluded_scenes": ["advice"]}, {"enabled": False}]:
            peer = VIEWS["rong"]
            peer = peer.model_copy(update={"policy": peer.policy.model_copy(update=patch)})
            self.assertFalse(build(lin, peer).recall(lin).candidates)
        for patch in [{"blocked_users": ["rong"]}, {"excluded_topics": ["radio-drama"]},
                      {"excluded_scenes": ["advice"]}, {"enabled": False}]:
            trigger = lin.model_copy(update={"policy": lin.policy.model_copy(update=patch)})
            self.assertNotIn("rong", idx.recall(trigger).candidates)

    def test_history_requires_two_owners_and_evaluation_requires_an_occasion(self):
        lin, jiang = VIEWS["lin"], VIEWS["jiang"]
        other = jiang.model_copy(update={"user_id": "other"})
        idx = build(other, jiang)
        self.assertEqual(set(idx.recall(lin).candidates), {"jiang"})
        old_only = lin.model_copy(update={"facts": [f for f in lin.facts if f.role == "known"]})
        recall = idx.recall(old_only)
        op, = idx.evaluate(old_only, recall)
        self.assertEqual((op.decision, op.reason_code), ("Skip", "no_basis"))

    def test_method_recall_and_permission_to_act_are_separate(self):
        lin, rong = VIEWS["lin"], VIEWS["rong"]
        idx = build(lin, rong)
        for invites, expected in [(lin.invitations, "Recommend"), ([], "Skip")]:
            trigger = lin.model_copy(update={"invitations": invites})
            recall = idx.recall(trigger)
            self.assertIn("rong", recall.candidates)
            op, = idx.evaluate(trigger, recall)
            self.assertEqual(op.decision, expected)
            if not invites:
                self.assertFalse(any(op.preview_for.values()))
        ask = next(i for i in lin.invitations if i.scene == "advice")
        incompatible = lin.model_copy(update={"invitations": [ask.model_copy(update={"channel": "in-person"})]})
        op, = idx.evaluate(incompatible, idx.recall(incompatible))
        self.assertEqual((op.decision, op.reason_code), ("Skip", "incompatible_channel"))

    def test_hot_bucket_physical_reads_stop_at_both_caps(self):
        template = VIEWS["han"]
        population = [template.model_copy(update={"user_id": f"hot-{n:05d}"}) for n in range(10000)]
        idx = build(*population)
        key, rows = next(iter(idx.buckets.items()))
        bucket = CountingBucket(rows)
        idx.buckets[key] = bucket
        self.assertEqual(len(bucket), 10000)
        a = idx.recall(population[0], rows=7, candidates=40)
        self.assertEqual((a.rows_scanned, bucket.reads, len(a.candidates), a.stop), (7, 7, 6, "row_budget"))
        b = idx.recall(population[0], rows=200, candidates=3, offset=5000)
        self.assertEqual((b.rows_scanned, bucket.reads, len(b.candidates), b.stop), (3, 10, 3, "candidate_budget"))
        self.assertTrue(set(a.candidates).isdisjoint(b.candidates))
        idx.recall(population[-1], rows=200, candidates=0)
        self.assertEqual(bucket.reads, 10)

    def test_report_keys_do_not_silently_gain_semantic_alignment(self):
        data = json.loads((corpus.ROOT / "review.json").read_text(encoding="utf-8"))
        reports = corpus.read_reports()
        drafts = [corpus.build_snapshot(uid, 1, items, {}, {}).view for uid, items in reports.items()]
        private = build(*drafts)
        self.assertEqual(private.posting_count, 0)
        self.assertTrue(all(private.recall(view).rows_scanned == 0 for view in drafts))
        for aligned in [False, True]:
            views = [corpus.reviewed_view(uid, reports[uid], review, date.fromisoformat(data["as_of"]), aligned)
                     for uid, review in data["people"].items()]
            idx = build(*views, day=date(2026, 12, 9))
            recall = idx.recall(views[0])
            self.assertEqual(bool(recall.candidates), aligned)
            self.assertEqual(Counter(o.decision for o in idx.evaluate(views[0], recall)),
                             {"Recommend": 1} if aligned else {})
