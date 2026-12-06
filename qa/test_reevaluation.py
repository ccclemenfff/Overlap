"""Exercise the hosted participant workflow and its trusted change reader on a disposable DB."""
from dataclasses import asdict, replace

from privacy_consent.reevaluation import acknowledge, pending_accounts
from .cohort import CORRECTED, PAST, fact, report
from .support import ProductCase


class ReevaluationTests(ProductCase):
    participant_host = True

    def pending(self):
        return pending_accounts(self.consent)

    def test_drafts_and_participant_reads_stay_quiet(self):
        client = self.agent["lin"]
        draft = self.ok(client.post("reports/preview", json={
            "version": 0, "text": report("lin", initial=True), "read_allowed": True, "use_model": False}))
        target = next(c["item_id"] for c in draft["changes"] if c["after"]["text"] == PAST)
        changed = self.ok(client.post(f"reports/{draft['draft_id']}/feedback", json={
            "target_id": target, "text": "更正为：" + CORRECTED, "use_model": False}))
        self.assertEqual(self.pending(), [])
        self.assertEqual(client.delete(f"reports/{changed['draft_id']}").status_code, 204)
        self.assertEqual(self.profile("lin")["version"], 0)
        self.assertEqual(self.pending(), [])

        self.import_report("lin")
        entry, = self.pending()
        self.assertEqual(entry.owner, self.identities["lin"][0])
        self.assertEqual(set(asdict(entry)), {"owner", "revision"})
        observer = self.me["qiao"]
        self.assertEqual(self.ok(observer.get("/me/grants")), [])
        self.assertEqual(self.ok(observer.get("/me/opportunities")), [])
        self.assertEqual(self.ok(self.agent["qiao"].get("discovery/changes")), [])
        self.assertEqual(self.profile("qiao")["items"], [])
        schema = self.ok(observer.get("/openapi.json"))
        self.assertFalse(any("reevaluat" in path or "pending-account" in path for path in schema["paths"]))
        self.assertEqual(self.pending(), [entry])
        self.assertTrue(acknowledge(self.consent, entry))
        self.profile("lin")
        self.ok(self.me["lin"].get("/me/grants"))
        self.ok(client.get("discovery/context-view"))
        self.assertEqual(self.pending(), [])

    def test_coalescing_stale_ack_and_isolation(self):
        self.import_report("lin")
        old, = self.pending()
        self.import_report("qiao")
        other = next(row for row in self.pending() if row.owner == self.identities["qiao"][0])
        text = fact("lin", "mix")["detail"]
        role = {"role": "skill", "key": "binaural-mix"}
        for _ in range(3):
            profile = self.bind("lin", text, role)
            item_id = self.item(profile, text)["id"]
            self.ok(self.agent["lin"].put(f"items/{item_id}/review", json={
                "version": profile["version"], "confirmed": True, "match_allowed": False}))
        pending = self.pending()
        self.assertEqual(len(pending), 2)
        new = next(row for row in pending if row.owner == old.owner)
        self.assertGreater(new.revision, old.revision)
        self.assertEqual(pending_accounts(self.consent, limit=1), [other])
        self.assertFalse(acknowledge(self.consent, old))
        self.assertFalse(acknowledge(self.consent, replace(new, revision=other.revision)))
        self.assertEqual(self.pending(), [other, new])
        self.assertTrue(acknowledge(self.consent, new))
        self.assertEqual(self.pending(), [other])
        self.bind("lin", text, role)
        self.assertFalse(acknowledge(self.consent, new))
        self.assertTrue(acknowledge(self.consent, other))
        remaining, = self.pending()
        self.assertEqual(remaining.owner, old.owner)
        self.assertGreater(remaining.revision, new.revision)

    def test_approved_preview_and_withdrawal_without_profile_version_change(self):
        self.import_report("lin")
        text = fact("lin", "mix")["detail"]
        profile = self.bind("lin", text, {"role": "skill", "key": "binaural-mix"})
        entry, = self.pending()
        self.assertTrue(acknowledge(self.consent, entry))
        path = "/me/items/" + self.item(profile, text)["id"] + "/preview"
        body = self.ok(self.me["lin"].get(path))
        self.assertEqual(self.pending(), [])
        grant = self.ok(self.me["lin"].put(path, json=body))
        approved, = self.pending()
        self.assertEqual(approved.owner, entry.owner)
        self.assertGreater(approved.revision, entry.revision)
        self.assertTrue(acknowledge(self.consent, approved))
        self.assertEqual(self.ok(self.me["lin"].put(path, json=body))["id"], grant["id"])
        self.assertEqual(self.pending(), [])
        self.assertEqual(self.me["lin"].delete("/me/grants/" + grant["id"]).status_code, 204)
        revoked, = self.pending()
        self.assertEqual(revoked.owner, entry.owner)
        self.assertGreater(revoked.revision, approved.revision)
        self.assertEqual(self.profile("lin")["version"], profile["version"])

    def test_withdrawal_and_signal_roll_back_together(self):
        self.import_report("lin")
        before = self.profile("lin")
        receipt, = self.ok(self.me["lin"].get("/me/grants"))
        saved, = self.pending()
        self.assertTrue(acknowledge(self.consent, saved))
        # Abort after the real withdrawal and before the real transaction commits.
        with self.assertRaisesRegex(RuntimeError, "QA rollback"):
            with self.consent.tx() as db:
                self.consent.revoke(db, saved.owner, receipt["id"])
                raise RuntimeError("QA rollback")
        self.assertEqual(self.pending(), [])
        self.assertEqual(self.profile("lin"), before)
        self.assertEqual(self.ok(self.me["lin"].get("/me/grants")), [receipt])
        self.assertEqual(self.me["lin"].delete("/me/grants/" + receipt["id"]).status_code, 204)
        withdrawn, = self.pending()
        self.assertEqual(withdrawn.owner, saved.owner)
        self.assertGreater(withdrawn.revision, saved.revision)
        self.assertEqual(self.profile("lin")["reports"], [])
