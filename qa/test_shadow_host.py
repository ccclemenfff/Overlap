"""Replay only this fixture's pending accounts through the read-only shadow index."""
from connection_discovery.models import DiscoveryRequest
from connection_discovery.shadow import ShadowIndex
from privacy_consent.agent_host import report_view
from privacy_consent.reevaluation import acknowledge, pending_accounts

from .cohort import CORRECTED, DAY, PAST, PEOPLE, WORK, fact
from .support import ProductCase


class ShadowHostTests(ProductCase):
    participant_host = True

    def setUp(self):
        super().setUp()
        self.views = {}

    def replay_pending(self):
        entries = pending_accounts(self.consent)
        self.assertTrue(entries, "Expected a committed change in the temporary host")
        with self.consent.tx(write=False) as db:
            for entry in entries:
                snapshot = self.consent.agent.discovery_snapshot_in(db, entry.owner)
                self.assertFalse(snapshot.unresolved_restriction)
                view, _, _ = report_view(db, entry.owner, snapshot)
                self.views[entry.owner] = view
        index = ShadowIndex(DiscoveryRequest(as_of=DAY, contexts=list(self.views.values())))
        results = {}
        for entry in entries:
            trigger = self.views[entry.owner]
            results[entry.owner] = index.evaluate(trigger, index.recall(trigger))
            self.assertTrue(acknowledge(self.consent, entry))
        for name in ("lin", "qiao"):
            self.assertEqual(self.cards(name), [])
        return results

    def test_pending_reports_find_peer_only_with_approved_previews(self):
        names = ("lin", "qiao")
        owners = {name: self.ok(self.me[name].get("/me"))["id"] for name in names}
        for name in names:
            self.import_report(name, initial=True)
        self.assertEqual(self.replay_pending(), {owner: [] for owner in owners.values()})

        self.correct("lin", PAST, CORRECTED)
        wording = {}
        for name in names:
            invite = next(i for i in PEOPLE[name]["invitations"] if i["scene"] == "collaboration")
            self.bind(name, WORK, {k: invite[k] for k in ("scene", "topics", "window", "channel")})
            wording[name] = []
            for fid in (("mix", "script") if name == "lin" else ("audio", "words")):
                current = fact(name, fid)
                text = CORRECTED if (name, fid) == ("lin", "script") else current["detail"]
                profile = self.bind(name, text, {"role": current["role"], "key": current["key"]})
                path = "/me/items/" + self.item(profile, text)["id"] + "/preview"
                proposal = self.ok(self.me[name].get(path))
                wording[name].append((path, proposal))

        def approve(name):
            grants = []
            for path, proposal in wording[name]:
                grant = self.ok(self.me[name].put(path, json=proposal))
                grants.append(grant["id"])
            return grants

        first = self.replay_pending()
        self.assertEqual(set(first), set(owners.values()))
        for decisions in first.values():
            self.assert_missing_preview(decisions)

        lin_grants = approve("lin")
        outcomes = self.replay_pending()
        self.assertEqual(set(outcomes), {owners["lin"]})
        self.assert_missing_preview(outcomes[owners["lin"]])

        approve("qiao")
        outcomes = self.replay_pending()
        self.assertEqual(set(outcomes), {owners["qiao"]})
        op, = outcomes[owners["qiao"]]
        self.assertEqual(set(op.users), set(owners.values()))
        self.assertEqual((op.opportunity_type, op.decision, op.reason_code),
                         ("collaboration", "Recommend", "supported_now"))
        for viewer, peer in (("lin", "qiao"), ("qiao", "lin")):
            self.assertCountEqual(op.preview_for[owners[viewer]], [p["text"] for _, p in wording[peer]])

        for grant_id in lin_grants:
            self.assertEqual(self.me["lin"].delete("/me/grants/" + grant_id).status_code, 204)
        outcomes = self.replay_pending()
        self.assertEqual(set(outcomes), {owners["lin"]})
        self.assert_missing_preview(outcomes[owners["lin"]])

    def assert_missing_preview(self, decisions):
        op, = decisions
        self.assertEqual((op.decision, op.reason_code), ("Skip", "no_preview"))
        self.assertFalse(any(op.preview_for.values()))
