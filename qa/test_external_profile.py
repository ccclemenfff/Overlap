"""External-AI text and binary screenshots on the Bearer-authenticated participant host."""
from importlib.util import find_spec
from pathlib import Path
import sys
from unittest import skipUnless
from unittest.mock import patch

from fastapi.testclient import TestClient

from personal_agent import screenshot_ocr
from .support import ProductCase


FIXTURES = Path(__file__).parent / "fixtures"
LINES = ("你希望认识一起交换路线图的朋友。", "你喜欢用蓝笔标出转弯处。", "你习惯把观展路线画成小图。")


class ExternalProfileTests(ProductCase):
    participant_host = True

    def preview(self, text, medium="text", **overrides):
        return self.agent["lin"].post("reports/preview", json={
            "input_kind": "external_profile", "source_medium": medium, "text": text,
            "source_label": "QA 虚构的外部 AI 描述", "version": 0, "read_allowed": True,
            "use_model": False, **overrides})

    def assert_private(self):
        view = self.ok(self.agent["lin"].get("discovery/context-view"))
        self.assertEqual((view["facts"], view["invitations"]), ([], []))
        grants = self.ok(self.me["lin"].get("/me/grants"))
        self.assertTrue(all(g["permission"] == "data_access" for g in grants))
        self.assertEqual(self.profile("qiao")["items"], [])
        self.assertEqual(self.ok(self.me["qiao"].get("/me/grants")), [])
        self.assertEqual(self.discover(), 0)
        self.assertEqual([self.cards(uid) for uid in ("lin", "qiao")], [[], []])

    def test_review_correct_and_accept_only_two_statements(self):
        text = "".join(LINES)
        draft = self.ok(self.preview(text))
        items = [change["after"] for change in draft["changes"]]
        self.assertEqual(len(items), len(LINES))
        for sentence, item in zip(LINES, items):
            self.assertIn(sentence.rstrip("。"), item["evidence"])
            self.assertEqual((item["kind"], item["intent"], item["confirmed"], item["match_allowed"]),
                             ("inference", "none", False, False))
        self.assertEqual(self.profile("lin")["version"], 0)
        self.assertEqual(self.ok(self.me["lin"].get("/me/grants")), [])
        original, edited, omitted = items
        corrected = "我用铅笔标出需要休息的地方。"
        changed = self.ok(self.agent["lin"].post(f"reports/{draft['draft_id']}/feedback", json={
            "target_id": edited["id"], "text": "更正为：" + corrected, "use_model": False}))
        changes = {c["item_id"]: c["after"] for c in changed["changes"]}
        self.assertEqual(changes[original["id"]], original)
        self.assertEqual(changes[omitted["id"]], omitted)
        self.assertIn(corrected.rstrip("。"), changes[edited["id"]]["text"])
        self.assertEqual(self.profile("lin")["items"], [])
        payload = {"draft_id": changed["draft_id"], "selected": [original["id"], edited["id"]]}
        self.assertEqual(self.agent["qiao"].post("commit", json=payload).status_code, 409)
        self.assertEqual(self.agent["lin"].post("commit", json={**payload, "draft_id": draft["draft_id"]}).status_code, 409)
        self.ok(self.agent["lin"].post("commit", json=payload))
        restored = self.profile("lin")
        self.assertEqual(restored["version"], 1)
        saved = {i["id"]: i for i in restored["items"]}
        self.assertEqual(set(saved), set(payload["selected"]))
        self.assertEqual(saved[original["id"]]["kind"], "inference")
        self.assertTrue(saved[original["id"]]["confirmed"])
        self.assertIn(corrected.rstrip("。"), saved[edited["id"]]["text"])
        self.assertEqual(saved[edited["id"]]["external_quote"], edited["external_quote"])
        self.assertEqual(saved[edited["id"]]["kind"], "inference")
        self.assertTrue(all(i["intent"] == "none" and not i["match_allowed"] for i in saved.values()))
        meta, = restored["reports"]
        self.assertEqual((meta["input_kind"], meta["source_medium"]), ("external_profile", "text"))
        self.assertTrue(all(i["report_id"] == meta["id"] for i in saved.values()))
        receipt, = self.ok(self.me["lin"].get("/me/grants"))
        self.assertEqual((receipt["source"], receipt["field"], receipt["permission"]),
                         ("agent_report", meta["id"], "data_access"))
        self.assertNotIn(omitted["text"].rstrip("。"), str(restored))
        self.assertEqual(self.agent["lin"].post("commit", json=payload).status_code, 409)
        self.assert_private()

    def test_read_permission_cancel_empty_selection_and_version_conflict(self):
        text = "\n".join(LINES)
        self.assertEqual(self.preview(text, read_allowed=False).status_code, 422)
        self.assertEqual(self.preview(text, use_model=True).status_code, 422)
        cancelled = self.ok(self.preview(text))
        body = {"draft_id": cancelled["draft_id"], "selected": [cancelled["changes"][0]["item_id"]]}
        self.assertEqual(self.agent["lin"].post("commit", json={**body, "selected": []}).status_code, 422)
        self.assertEqual(self.agent["lin"].delete("reports/" + cancelled["draft_id"]).status_code, 204)
        self.assertEqual(self.agent["lin"].post("commit", json=body).status_code, 409)
        self.assertEqual(self.profile("lin")["reports"], [])
        self.assertEqual(self.ok(self.me["lin"].get("/me/grants")), [])
        stale = self.ok(self.preview(text))
        self.import_report("lin")
        before = self.profile("lin")
        self.assertTrue(any(i["kind"] == "fact" for i in before["items"]))
        self.assertEqual(self.preview(text).status_code, 409)
        self.assertEqual(self.agent["lin"].post("commit", json={
            "draft_id": stale["draft_id"], "selected": [stale["changes"][0]["item_id"]]}).status_code, 409)
        self.assertEqual(self.profile("lin"), before)
        self.assert_private()

    def test_screenshot_requires_account_and_explicit_read(self):
        path = "/api/personal-agent/reports/screenshot-text"
        upload = {"content": (FIXTURES / "external-profile.png").read_bytes(),
                  "headers": {"Content-Type": "image/png"}}
        with TestClient(self.me["lin"].app) as anonymous:
            response = anonymous.post(path, params={"read_allowed": "true"}, **upload)
            self.assertEqual(response.status_code, 401)
        for params in ({}, {"read_allowed": "false"}):
            response = self.me["lin"].post(path, params=params, **upload)
            self.assertEqual(response.status_code, 403)
        broken = self.me["lin"].post(path, params={"read_allowed": "true"}, content=b"",
                                     headers={"Content-Type": "image/png"})
        self.assertEqual(broken.status_code, 422)
        self.assertEqual(self.profile("lin")["version"], 0)
        self.assertEqual(self.ok(self.me["lin"].get("/me/grants")), [])

    def test_missing_ocr_keeps_text_review_available(self):
        screenshot_ocr._engine.cache_clear()
        self.addCleanup(screenshot_ocr._engine.cache_clear)
        with patch.dict(sys.modules, {"rapidocr_onnxruntime": None}):
            failed = self.agent["lin"].post("reports/screenshot-text?read_allowed=true",
                content=(FIXTURES / "external-profile.png").read_bytes(), headers={"Content-Type": "image/png"})
        self.assertEqual(failed.status_code, 503)
        self.assertIn("粘贴文字", failed.json()["detail"])
        self.assertEqual(self.profile("lin")["version"], 0)
        self.assertEqual(self.ok(self.me["lin"].get("/me/grants")), [])
        draft = self.ok(self.preview(LINES[0]))
        saved = self.commit("lin", draft)
        self.assertEqual(saved["version"], 1)
        self.assert_private()

    @skipUnless(find_spec("rapidocr_onnxruntime") and find_spec("PIL"),
                "Real PNG/JPEG recognition requires personal_agent/requirements-ocr.txt")
    def test_local_ocr_png_jpeg_to_reviewed_profile(self):
        path = "reports/screenshot-text?read_allowed=true"
        for name, mime in (("external-profile.png", "image/png"), ("external-profile.jpg", "image/jpeg")):
            with self.subTest(mime=mime):
                image = (FIXTURES / name).read_bytes()
                ocr = self.ok(self.agent["lin"].post(path, content=image, headers={"Content-Type": mime}))
                self.assertEqual(set(ocr), {"text"})
                joined = "".join(ocr["text"].split())
                for phrase in ("散步路线", "交换地图"):
                    self.assertIn(phrase, joined)
                self.assertEqual(self.profile("lin")["version"], 0)
                self.assertEqual(self.ok(self.me["lin"].get("/me/grants")), [])
                draft = self.ok(self.preview(ocr["text"], "screenshot"))
                items = [c["after"] for c in draft["changes"]]
                self.assertGreaterEqual(len(items), 2)
                self.assertTrue(all(i["kind"] == "inference" and i["intent"] == "none"
                                    and not i["confirmed"] and not i["match_allowed"] for i in items))
                if mime == "image/png":
                    self.assertEqual(self.agent["lin"].delete("reports/" + draft["draft_id"]).status_code, 204)
                else:
                    chosen = items[0]["id"]
                    self.ok(self.agent["lin"].post("commit", json={"draft_id": draft["draft_id"], "selected": [chosen]}))
                    restored = self.profile("lin")
                    self.assertEqual([i["id"] for i in restored["items"]], [chosen])
                    self.assertEqual(restored["reports"][0]["source_medium"], "screenshot")
                    self.assertEqual(restored["version"], 1)
        self.assert_private()
