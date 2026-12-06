import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from personal_agent.storage import Store as AgentStore
from qa.cohort import PEOPLE, WORK, fact, report
from qa.support import ProductCase

from .policy import Grant
from .reevaluation import PendingAccount, acknowledge, install, pending_accounts
from .store import SCHEMA, Store


class SignalTests(ProductCase):
    participant_host = True

    def entry(self, uid):
        entry, = pending_accounts(self.consent)
        self.assertEqual(entry.owner, self.identities[uid][0])
        return entry

    def test_drafts_reads_and_duplicate_writes_are_quiet(self):
        uid = "lin"
        client = self.me[uid]
        draft = self.ok(self.agent[uid].post("reports/preview", json={
            "version": 0, "read_allowed": True, "text": report(uid)}))
        self.assertEqual(self.agent[uid].delete("reports/" + draft["draft_id"]).status_code, 204)
        self.profile(uid)
        self.cards(uid)
        self.ok(client.get("/me/grants"))
        self.manual(uid, "email", "private@example.test")
        self.assertEqual(pending_accounts(self.consent), [])
        grant = self.grant(uid, "email", "intro")
        first = self.entry(uid)
        self.assertEqual(self.grant(uid, "email", "intro"), grant)
        self.assertEqual(client.put("/me/data/manual/email", content=b"private@example.test").status_code, 204)
        self.assertEqual(self.entry(uid), first)
        self.assertEqual(client.put("/me/data/manual/email", content=b"new@example.test").status_code, 204)
        changed = self.entry(uid)
        self.assertGreater(changed.revision, first.revision)
        self.assertEqual(client.delete("/me/grants/" + grant).status_code, 204)
        revoked = self.entry(uid)
        self.assertGreater(revoked.revision, changed.revision)
        self.assertEqual(client.delete("/me/grants/" + grant).status_code, 204)
        self.assertEqual(self.entry(uid), revoked)

    def test_report_intent_matching_and_item_disclosure(self):
        uid = "lin"
        self.import_report(uid)
        published = self.entry(uid)
        f = fact(uid, "mix")
        item = self.item(self.profile(uid), f["detail"])
        binding = {"role": f["role"], "key": f["key"]}
        self.bind(uid, f["detail"], binding)
        reviewed = self.entry(uid)
        self.assertGreater(reviewed.revision, published.revision)
        self.bind(uid, f["detail"], binding)
        self.assertEqual(self.entry(uid), reviewed)
        invite = next(i for i in PEOPLE[uid]["invitations"] if i["scene"] == "collaboration")
        self.bind(uid, WORK, {k: invite[k] for k in ("scene", "topics", "channel", "window")})
        intent = self.entry(uid)
        self.assertGreater(intent.revision, reviewed.revision)
        path = f"/me/items/{item['id']}/preview"
        proposal = self.ok(self.me[uid].get(path))
        self.assertEqual(self.entry(uid), intent)
        gid = self.ok(self.me[uid].put(path, json=proposal))["id"]
        approved = self.entry(uid)
        self.assertGreater(approved.revision, intent.revision)
        self.assertEqual(self.ok(self.me[uid].put(path, json=proposal))["id"], gid)
        self.assertEqual(self.entry(uid), approved)
        self.assertEqual(self.me[uid].delete("/me/grants/" + gid).status_code, 204)
        revoked = self.entry(uid)
        self.assertGreater(revoked.revision, approved.revision)
        self.ok(self.agent[uid].put(f"items/{item['id']}/review", json={
            "version": self.profile(uid)["version"], "confirmed": True, "match_allowed": False,
            "binding": binding}))
        withdrawn = self.entry(uid)
        self.assertGreater(withdrawn.revision, revoked.revision)
        receipt, = [g for g in self.ok(self.me[uid].get("/me/grants")) if g["source"] == "agent_report"]
        self.assertEqual(self.me[uid].delete("/me/grants/" + receipt["id"]).status_code, 204)
        self.assertGreater(self.entry(uid).revision, withdrawn.revision)
        self.assertEqual(self.profile(uid)["items"], [])
        self.assertEqual(self.cards(uid), [])

    def test_manual_intent_data_and_its_read_grant(self):
        uid = "qiao"
        client = self.me[uid]
        self.grant(uid, "invitation", "match")
        match = self.entry(uid)
        gid = self.grant(uid, "invitation", "read")
        readable = self.entry(uid)
        self.assertGreater(readable.revision, match.revision)
        self.assertEqual(client.put("/me/data/manual/invitation", content=b"reading").status_code, 204)
        imported = self.entry(uid)
        self.assertGreater(imported.revision, readable.revision)
        self.assertEqual(client.delete("/me/grants/" + gid).status_code, 204)
        self.assertGreater(self.entry(uid).revision, imported.revision)
        with self.consent.tx(write=False) as db:
            self.assertIsNone(db.execute("SELECT 1 FROM data WHERE field='invitation'").fetchone())

    def test_old_batch_cannot_clear_new_work_across_restart(self):
        first_id = self.grant("lin", "activity", "match")
        reader = Store(self.consent.path)
        first, = pending_accounts(reader)
        self.grant("qiao", "invitation", "match")
        self.assertEqual(self.me["lin"].delete("/me/grants/" + first_id).status_code, 204)
        self.assertFalse(acknowledge(reader, first))
        other, latest = pending_accounts(reader)
        self.assertEqual(pending_accounts(reader, limit=1), [other])
        self.assertEqual(other.owner, self.identities["qiao"][0])
        self.assertEqual(latest.owner, first.owner)
        self.assertGreater(latest.revision, first.revision)
        self.assertFalse(acknowledge(reader, PendingAccount(first.owner, other.revision)))
        self.assertTrue(acknowledge(reader, latest))
        self.assertTrue(acknowledge(reader, other))
        self.assertFalse(acknowledge(reader, latest))
        self.assertEqual(pending_accounts(Store(self.consent.path)), [])
        self.grant("lin", "activity", "match")
        self.assertGreater(self.entry("lin").revision, latest.revision)
        self.assertFalse(acknowledge(reader, latest))

    def test_business_and_signal_rollback_together(self):
        uid = "lin"
        owner = self.identities[uid][0]
        self.grant(uid, "activity", "match")
        before = self.entry(uid)
        with self.assertRaisesRegex(RuntimeError, "abort grant"):
            with self.consent.tx() as db:
                self.consent.grant(db, owner, Grant(source="manual", field="invitation",
                                   permission="matching", purpose="discovery", audience="service"))
                self.assertGreater(db.execute("SELECT revision FROM pending_reevaluations").fetchone()[0],
                                   before.revision)
                self.assertEqual(pending_accounts(self.consent), [before])  # separate reader, before commit
                raise RuntimeError("abort grant")
        self.assertEqual(self.entry(uid), before)
        self.assertEqual(len(self.ok(self.me[uid].get("/me/grants"))), 1)
        draft = self.ok(self.agent[uid].post("reports/preview", json={
            "version": 0, "read_allowed": True, "text": report(uid)}))
        # A later write in the Agent's own transaction fails after it inserted the item.
        with self.consent.tx() as db:
            db.execute("""CREATE TRIGGER fail_history BEFORE INSERT ON history BEGIN
                SELECT RAISE(ABORT,'abort report'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "abort report"):
            self.consent.agent.commit(owner, draft["draft_id"], [c["item_id"] for c in draft["changes"]])
        self.assertEqual(self.entry(uid), before)
        self.assertEqual(self.profile(uid)["items"], [])


class MigrationTests(TestCase):
    def test_existing_db_is_seeded_once_and_migration_can_retry(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "legacy.db"
            db = sqlite3.connect(path)
            try:
                db.executescript(SCHEMA)
                db.executemany("INSERT INTO users VALUES(?,?)", [("old", "hash1"), ("unused", "hash2")])
                db.execute("""INSERT INTO grants VALUES('g','old','manual','summary','disclosure',
                    'recommendation','recommended_peer','t1','t2','revoked')""")
                db.commit()
                AgentStore(path)
                db.execute("BEGIN IMMEDIATE")
                install(db)
                db.rollback()
                self.assertIsNone(db.execute("""SELECT 1 FROM sqlite_schema
                    WHERE name='pending_reevaluations' OR name LIKE 'reevaluate_%'""").fetchone())
            finally:
                db.close()
            store = Store(path)
            entry, = pending_accounts(store)
            self.assertEqual(entry.owner, "old")
            with store.tx() as db:
                self.assertEqual(db.execute("SELECT status FROM grants WHERE id='g'").fetchone()[0], "revoked")
                self.assertEqual({r["name"] for r in db.execute("PRAGMA table_info(pending_reevaluations)")},
                                 {"owner", "revision"})
            self.assertTrue(acknowledge(store, entry))
            self.assertEqual(pending_accounts(Store(path)), [])
