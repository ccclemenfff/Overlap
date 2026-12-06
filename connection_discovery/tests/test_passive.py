from datetime import date
from pathlib import Path
import unittest

from connection_discovery.models import DiscoveryRequest
from connection_discovery.passive import PassiveReview


class PassiveReviewTests(unittest.TestCase):
    def setUp(self):
        cohort = Path(__file__).resolve().parents[1] / "examples/cohort.json"
        request = DiscoveryRequest.model_validate_json(cohort.read_bytes())
        self.pair = [v for v in request.contexts if v.user_id in {"han", "xu"}]
        self.review = PassiveReview()

    def test_no_new_input_opens_and_closes_existing_window_once(self):
        def step(day):
            return [e["status"] for e in self.review.update(self.pair, date(2026, 12, day))]
        self.assertEqual(step(6), ["Defer"])
        self.assertEqual(step(7), [])
        self.assertEqual(step(11), ["Recommend"])
        self.assertEqual(step(11), [])
        self.assertEqual(step(21), ["withdrawn"])

    def test_latest_permission_and_intent_win_even_with_same_snapshot_version(self):
        a, b = self.pair
        for update in ({"invitations": []}, {"facts": []},
                       {"policy": a.policy.model_copy(update={"pause_all_until_resume": True})}):
            review = PassiveReview()
            review.update([a, b], date(2026, 12, 6))
            changed = a.model_copy(update=update)
            events = review.update([changed, b], date(2026, 12, 11))
            self.assertNotIn("Recommend", [e["status"] for e in events])
            self.assertFalse(any(op.decision == "Recommend" for op in review.opportunities.values()))

    def test_prior_host_opportunity_is_not_proposed_again(self):
        today = date(2026, 12, 11)
        [created] = self.review.update(self.pair, today)
        handled = {created["opportunity_id"]}
        [closed] = self.review.update(self.pair, today, handled)
        self.assertEqual(closed["status"], "withdrawn")
        self.assertEqual(PassiveReview().update(self.pair, today, handled), [])
