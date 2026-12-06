"""V2.2 participation evidence from the eight fictional reports."""
from datetime import date
import json
from unittest import TestCase

from connection_discovery import discover
from connection_discovery.examples.report_corpus.replay import ROOT, read_reports, reviewed_view


class ParticipationTests(TestCase):
    def setUp(self):
        reports = read_reports()
        review = json.loads((ROOT / "review.json").read_text(encoding="utf-8"))
        confirmed = date.fromisoformat(review["as_of"])
        self.views = {uid: reviewed_view(uid, reports[uid], data, confirmed, aligned=True)
                      for uid, data in review["people"].items()}

    def evaluate(self, views):
        op, = discover({"as_of": date(2026, 12, 9), "contexts": list(views.values())}).opportunities
        return op

    def test_one_online_consultation_in_both_invitation_windows(self):
        op = self.evaluate(self.views)
        self.assertEqual((op.decision, op.reason_code, op.opportunity_type), ("Recommend", "supported_now", "advice"))
        self.assertEqual((op.timing.window.start, op.timing.window.end), (date(2026, 12, 9), date(2026, 12, 11)))
        evidence = {(e.user_id, e.source_ref) for e in op.evidence}
        for uid, peer in (("cheng-ye", "gu-qiao"), ("gu-qiao", "cheng-ye")):
            invite, = self.views[uid].invitations
            self.assertEqual(invite.channel, "online")
            self.assertIn("一次", invite.detail)
            self.assertEqual(op.intent_basis[uid], invite.detail)
            self.assertIn((uid, invite.source_ref), evidence)
            self.assertEqual(op.preview_for[peer], [self.views[uid].facts[0].preview])

    def test_each_role_requires_its_own_invitation(self):
        for missing in ("cheng-ye", "gu-qiao"):
            with self.subTest(missing=missing):
                views = dict(self.views)
                # A counterfactual evidence gap, leaving the approved fact in place.
                views[missing] = views[missing].model_copy(update={"invitations": []})
                op = self.evaluate(views)
                self.assertEqual((op.decision, op.reason_code), ("Skip", "missing_intent"))
                self.assertEqual(op.preview_for, {uid: [] for uid in views})
