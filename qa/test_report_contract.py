"""Mobile report HTTP contract with a durable personal Agent and fictional Markdown."""
from datetime import datetime

from personal_agent.storage import Store
from .cohort import CORRECTED, PAST, ROOT
from .support import ProductCase


FILE = ROOT / "qa/fixtures/lin-report.md"
BODY = FILE.read_text(encoding="utf-8")


class ReportContractTests(ProductCase):
    def preview(self, **fields):
        payload = {"text": BODY, "version": 0, "use_model": False, "read_allowed": True, **fields}
        return self.agent["lin"].post("reports/preview", json=payload)

    @staticmethod
    def commit_payload(draft):
        return {"draft_id": draft["draft_id"], "selected": [c["item_id"] for c in draft["changes"]]}

    def unchanged(self, before):
        self.assertEqual(self.profile("lin"), before)
        self.assertEqual(self.ok(self.agent["lin"].get("versions")), [])
        self.assertEqual(self.cards("lin"), [])

    def test_paste_revise_sentence_and_overall_confirm_reopen(self):
        before = self.profile("lin")
        draft = self.ok(self.preview(source_label="林禾粘贴的报告"))
        self.unchanged(before)
        items = {c["item_id"]: c["after"] for c in draft["changes"]}
        target = next(k for k, i in items.items() if i["text"] == PAST)
        self.assertIn(target, {s["item_id"] for s in draft["sentences"]})
        local = self.ok(self.agent["lin"].post(f"reports/{draft['draft_id']}/feedback", json={
            "target_id": target, "text": "更正为：" + CORRECTED, "use_model": False}))
        self.unchanged(before)
        changed = {c["item_id"]: c["after"] for c in local["changes"]}
        self.assertEqual(changed[target]["text"].rstrip("。"), CORRECTED.rstrip("。"))
        self.assertEqual({k: v for k, v in changed.items() if k != target},
                         {k: v for k, v in items.items() if k != target})
        note = "我希望认识一起校对导览的伙伴"
        overall = self.ok(self.agent["lin"].post(f"reports/{local['draft_id']}/feedback", json={
            "text": note, "use_model": False}))
        self.unchanged(before)
        final = {c["item_id"]: c["after"] for c in overall["changes"]}
        self.assertEqual({k: final[k] for k in changed}, changed)
        self.assertIn(note, [v["text"] for k, v in final.items() if k not in changed])
        self.assertEqual(self.agent["lin"].post("commit", json=self.commit_payload(draft)).status_code, 409)
        saved = self.commit("lin", overall)
        self.personal = Store(self.personal.path)  # new store handle, same persistent DB
        restored = self.profile("lin")
        self.assertGreater(restored["version"], before["version"])
        for key in ("version", "reports", "items", "sentences", "description"):
            self.assertEqual(restored[key], saved[key])
        metadata, = restored["reports"]
        self.assertEqual(metadata["source_label"], "林禾粘贴的报告")
        self.assertIn("两段试听笔记", metadata["scope"])
        self.assertIn("未授权", metadata["boundaries"])
        self.assertTrue(metadata["read_allowed"])
        self.assertIsNotNone(datetime.fromisoformat(metadata["created_at"]).tzinfo)
        self.assertTrue(all(i["report_id"] == metadata["id"] for i in restored["items"]))
        bird = self.item(restored, "我长期独自观察过境水鸟。")
        self.assertEqual((bird["source_hint"], bird["time_hint"], bird["kind"], bird["evidence"]),
                         ("周末手记", "长期", "fact", bird["text"]))
        self.assertFalse(any(i["match_allowed"] for i in restored["items"]))
        view = self.ok(self.agent["lin"].get("discovery/context-view"))
        self.assertEqual((view["facts"], view["invitations"]), ([], []))
        self.assertEqual(self.ok(self.me["lin"].get("/me/grants")), [])
        self.assertEqual(self.discover(), 0)
        self.assertEqual(self.cards("qiao"), [])

    def test_file_payload_and_partial_commit(self):
        draft = self.ok(self.preview(filename=FILE.name))
        self.assertEqual(draft["report"]["filename"], FILE.name)
        self.assertEqual(self.profile("lin")["reports"], [])
        row = next(c for c in draft["changes"] if c["after"]["text"] == PAST)
        saved = self.ok(self.agent["lin"].post("commit", json={
            "draft_id": draft["draft_id"], "selected": [row["item_id"]]}))
        only, = saved["items"]
        self.assertEqual((only["id"], only["text"], only["time_hint"]), (row["item_id"], PAST, "过去"))
        self.assertEqual(self.profile("lin")["reports"][0]["filename"], FILE.name)

    def test_cancel_clarification_invalid_read_and_stale_version(self):
        before = self.profile("lin")
        for fields in ({"read_allowed": False}, {"text": "   "}, {"filename": "report.png"}):
            self.assertEqual(self.preview(**fields).status_code, 422)
            self.unchanged(before)
        discarded = self.ok(self.preview())
        path = "reports/" + discarded["draft_id"]
        clarify = self.ok(self.agent["lin"].post(path + "/feedback", json={"text": "是否需要改？"}))
        self.assertTrue(clarify["question"])
        self.assertFalse(clarify["changes"])
        self.assertEqual(self.agent["lin"].delete(path).status_code, 204)
        self.assertEqual(self.agent["lin"].post("commit", json=self.commit_payload(discarded)).status_code, 409)
        self.unchanged(before)
        first = self.ok(self.preview())
        competing = self.ok(self.preview(filename=FILE.name))
        self.commit("lin", first)
        stable = self.profile("lin")
        self.assertEqual(self.preview(version=0).status_code, 409)
        self.assertEqual(self.agent["lin"].post("commit", json=self.commit_payload(competing)).status_code, 409)
        self.assertEqual(self.profile("lin"), stable)
