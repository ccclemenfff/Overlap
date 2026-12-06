"""Participant-facing discussion grants on a second topic, using two fresh reports."""
from qa.cohort import DAY
from qa.support import ProductCase


class DiscussionConsentTests(ProductCase):
    participant_host = True

    def test_preview_requires_both_approvals_and_stops_on_withdrawal(self):
        observations = {"lin": "我用蓝色卡片记下阅读时遇到的问题。",
                        "qiao": "我在读书笔记里给段落加上三角符号。"}
        invitation = "我愿意和同伴讨论阅读时如何记录问题。"
        paths, wording = {}, {}
        for uid, text in observations.items():
            report = "\n".join(["## 有依据的个人线索", f"- {text}｜本人明确表达｜私人笔记｜近期",
                                "## 我期待的连接", "**想认识或一起做什么**", invitation])
            draft = self.ok(self.agent[uid].post("reports/preview", json={
                "version": 0, "read_allowed": True, "text": report}))
            profile = self.commit(uid, draft)
            item_id = self.item(profile, text)["id"]
            paths[uid] = f"/me/items/{item_id}/preview"
            self.bind(uid, text, {"role": "perspective", "key": "private-notebook"})
            self.assertEqual(self.me[uid].get(paths[uid]).status_code, 422)
            self.bind(uid, text, {"role": "perspective", "key": "reading"})
            self.bind(uid, invitation, {"scene": "discussion", "topics": ["reading"], "channel": "online",
                                        "window": {"start": DAY, "end": DAY}})
            wording[uid] = self.ok(self.me[uid].get(paths[uid]))
            self.assertIn("阅读", wording[uid]["text"])
            self.assertEqual((wording[uid]["purpose"], wording[uid]["audience"]),
                             ("recommendation", "recommended_peer"))
            self.introduction_fields(uid)

        self.assertEqual(self.discover(), 0)
        self.ok(self.me["lin"].put(paths["lin"], json=wording["lin"]))
        self.assertEqual(self.discover(), 0)
        self.assertEqual([self.cards(uid) for uid in observations], [[], []])
        grant = self.ok(self.me["qiao"].put(paths["qiao"], json=wording["qiao"]))
        self.assertEqual(self.discover(), 1)
        for uid, peer in (("lin", "qiao"), ("qiao", "lin")):
            card, = self.cards(uid)
            self.assertEqual(card["explanation"]["scene"], "discussion")
            self.assertEqual(card["summary"], wording[peer]["text"])
            self.assertNotIn(observations[peer].rstrip("。"), str(card))
        oid = card["id"]
        self.accept_both("lin", "qiao", oid)
        self.assertEqual(self.me["qiao"].delete("/me/grants/" + grant["id"]).status_code, 204)
        for uid in observations:
            closed = self.ok(self.me[uid].get("/me/opportunities/" + oid))
            self.assertEqual(closed["state"], "Revoked")
            self.assertEqual(set(closed), {"id", "state", "your_side"})
            self.assertEqual(self.cards(uid), [closed])
