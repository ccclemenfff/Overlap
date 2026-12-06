"""A contradictory model suggestion must never authorize a participant card."""
from unittest.mock import patch

from personal_agent import model
from qa.cohort import PAST
from qa.support import ProductCase


class FeedbackProjectionTest(ProductCase):
    participant_host = True

    def test_confirmed_exclusion_invalidates_card_and_blocks_regeneration(self):
        self.import_report("lin", initial=True)
        before = self.profile("lin")
        original = self.item(before, PAST)
        for uid in ("lin", "qiao"):
            self.enroll_walk(uid)
        self.assertEqual(self.discover(), 1)
        oid = self.cards("lin")[0]["id"]

        negative = "最近不要给我推荐散步伙伴"
        flipped = model.Edit(operation="replace", target_id=original["id"], category="preference_adjustment",
                             quote="给我推荐散步伙伴", description="你长期想认识散步伙伴",
                             kind="fact", horizon="long_term", intent="seek")
        payload = {"text":"这段经历请保留，但" + negative + "。", "target_id":original["id"],
                   "version":before["version"], "use_model":True}
        with patch.object(model,"enabled",return_value=True), patch.object(model,"complete",return_value=model.Edits(edits=[flipped])):
            draft = self.ok(self.agent["lin"].post("feedback/preview", json=payload))
        self.assertEqual(self.profile("lin"), before)
        after = self.commit("lin", draft)
        self.assertEqual(self.item(after, PAST), original)
        self.assertEqual(self.item(after, negative)["intent"], "exclude")
        # The existing card closes immediately, even before a topic key has been bound.
        path = f"/me/opportunities/{oid}"
        self.assertEqual(self.me["qiao"].post(path+"/decision", json={"action":"accept"}).status_code, 409)
        self.bind("lin", negative, {"excluded_topics":["walking"]})
        self.assertEqual(self.discover(), 0)
        for uid in ("lin","qiao"):
            self.assertEqual(self.ok(self.me[uid].get(path))["state"], "Revoked")
            self.assertFalse(any(c["state"] == "Pending" for c in self.cards(uid)))

