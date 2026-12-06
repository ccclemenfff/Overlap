"""Screenshot import boundaries and optional real, offline Chinese OCR smoke test."""
import importlib.util
from io import BytesIO
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from . import screenshot_ocr as ocr
from .api import app


PATH = "/api/personal-agent/reports/screenshot-text"
HAS_OCR = all(importlib.util.find_spec(name) for name in ("PIL", "numpy", "rapidocr_onnxruntime"))


def fictional_image(file_format="PNG", *, draw_text=False):
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (700, 180), "white")
    if draw_text:
        font_paths = [os.getenv("OVERLAP_OCR_TEST_FONT"), "C:/Windows/Fonts/msyh.ttc",
                      "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                      "/System/Library/Fonts/PingFang.ttc"]
        font_file = next((p for p in font_paths if p and Path(p).is_file()), None)
        if font_file is None:
            raise unittest.SkipTest("Set OVERLAP_OCR_TEST_FONT to a Chinese font for the real smoke test")
        font = ImageFont.truetype(font_file, 48)
        draw = ImageDraw.Draw(image)
        draw.text((30, 12), "我在学习画船", font=font, fill="black")
        draw.text((30, 90), "Friday 2026", font=font, fill="black")
    output = BytesIO()
    image.save(output, file_format)
    return output.getvalue()


class ScreenshotOCRTests(unittest.TestCase):
    def setUp(self):
        self.client = self.enterContext(TestClient(app))

    def post(self, body=b"_", mime="image/png", consent="true"):
        return self.client.post(PATH, params={"read_allowed": consent}, content=body,
                                headers={"Content-Type": mime})

    def test_require_consent_and_bound_body_before_ocr(self):
        with patch.object(ocr, "_recognize", side_effect=AssertionError("unexpected OCR")):
            self.assertEqual(self.client.post(PATH, content=b"image").status_code, 403)
            self.assertEqual(self.post(consent="false").status_code, 403)
            self.assertEqual(self.post(mime="text/plain").status_code, 415)
            self.assertEqual(self.post(body=b"").status_code, 422)
            with patch.object(ocr, "MAX_IMAGE_BYTES", 4):
                self.assertEqual(self.post(body=b"12345").status_code, 413)

    @unittest.skipUnless(HAS_OCR, "requires optional OCR dependencies")
    def test_format_size_and_empty_output(self):
        image = fictional_image()
        with patch.object(ocr, "_engine") as engine:
            self.assertEqual(self.post(body=b"invalid").status_code, 422)
            self.assertEqual(self.post(body=image, mime="image/jpeg").status_code, 415)
            with patch.object(ocr, "MAX_PIXELS", 10):
                self.assertEqual(self.post(body=image).status_code, 413)
            engine.assert_not_called()
            engine.return_value.return_value = (None, None)
            self.assertEqual(self.post(body=image).status_code, 422)

    def test_missing_ocr_dependency(self):
        with patch.dict("sys.modules", {"PIL": None}):
            self.assertEqual(self.post().status_code, 503)

    @unittest.skipUnless(HAS_OCR, "requires optional OCR dependencies")
    def test_webp_rejections_before_ocr(self):
        from PIL import Image, features
        with patch.object(ocr, "_engine") as engine:
            with patch.object(features, "check", return_value=False):
                response = self.post(mime="image/webp")
                self.assertEqual(response.status_code, 503)
                self.assertIn("WebP", response.json()["detail"])
                self.assertEqual(self.post(body=b"invalid", mime="image/png").status_code, 422)
            if not features.check("webp"):
                self.skipTest("WebP fixtures require libwebp")
            still = fictional_image("WEBP")
            self.assertEqual(self.post(body=still, mime="image/png").status_code, 415)
            self.assertEqual(self.post(body=fictional_image(), mime="image/webp").status_code, 415)
            with patch.object(ocr, "MAX_PIXELS", 100):
                self.assertEqual(self.post(body=still, mime="image/webp").status_code, 413)
            with patch.object(ocr, "MAX_IMAGE_BYTES", len(still)-1):
                self.assertEqual(self.post(body=still, mime="image/webp").status_code, 413)
            frame = Image.new("RGB", (32, 32), "white")
            encoded = BytesIO()
            frame.save(encoded, "WEBP", save_all=True, append_images=[Image.new("RGB",frame.size,"black")], duration=100)
            self.assertEqual(self.post(body=encoded.getvalue(), mime="image/webp").status_code, 415)
            engine.assert_not_called()

    @unittest.skipUnless(HAS_OCR, "requires optional OCR dependencies")
    def test_webp_offline_ocr_to_edited_profile(self):
        from PIL import features
        from privacy_consent.api import create_app
        from privacy_consent.store import Store
        if not features.check("webp"):
            self.skipTest("WebP fixture requires libwebp")
        base = "/api/personal-agent"
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory) / "synthetic.sqlite3")
            _, token = store.create_user()
            with TestClient(create_app(store), headers={"Authorization": f"Bearer {token}"}) as host, patch(
                    "socket.socket.connect", side_effect=AssertionError("unexpected network access")):
                result = host.post(PATH+"?read_allowed=true", content=fictional_image("WEBP", draw_text=True),
                                   headers={"Content-Type":"image/webp"})
                self.assertEqual(result.status_code, 200, result.text)
                lines = "".join(result.json()["text"].split())
                self.assertIn("我在学习画船", lines)
                self.assertIn("Friday2026", lines)
                self.assertEqual(host.get(base+"/profile").json()["version"], 0)
                edited = lines.split("Friday")[0] + "，最近开始练习速写。"
                preview = host.post(base+"/reports/preview", json={"version":0, "input_kind":"external_profile",
                    "source_medium":"screenshot","read_allowed":True,"use_model":False,"filename":"测试.WeBp","text":edited})
                self.assertEqual(preview.status_code, 200, preview.text)
                draft = preview.json()
                saved = host.post(base+"/commit", json={"draft_id":draft["draft_id"],"selected":[draft["changes"][0]["item_id"]]})
                self.assertEqual(saved.status_code, 200, saved.text)
                profile = host.get(base+"/profile").json()
                self.assertEqual(profile["reports"][0]["filename"], "测试.WeBp")
                self.assertEqual(profile["items"][0]["external_quote"], edited)
                self.assertFalse(profile["items"][0]["match_allowed"])

    def test_participant_host_checks_owner_and_never_creates_a_draft(self):
        from privacy_consent.api import create_app
        from privacy_consent.store import Store

        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory) / "host.sqlite3")
            _, token = store.create_user()
            with TestClient(create_app(store)) as host, patch.object(ocr, "_recognize", return_value="待校对") as read:
                headers = {"Content-Type": "image/png"}
                path = PATH + "?read_allowed=true"
                self.assertEqual(host.post(path, content=b"x", headers=headers).status_code, 401)
                read.assert_not_called()
                headers["Authorization"] = f"Bearer {token}"
                self.assertEqual(host.post(path, content=b"x", headers=headers).json(), {"text": "待校对"})
            with store.tx(write=False) as db:
                for table in ("items", "report_metadata", "drafts", "grants", "opportunities"):
                    self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0, table)

    @unittest.skipUnless(HAS_OCR, "requires optional OCR dependencies")
    def test_real_offline_chinese_and_english(self):
        with patch("socket.socket.connect", side_effect=AssertionError("unexpected network access")):
            for fmt, mime in (("PNG", "image/png"), ("JPEG", "image/jpeg")):
                with self.subTest(format=fmt):
                    result = self.post(fictional_image(fmt, draw_text=True), mime=mime)
                    self.assertEqual(result.status_code, 200, result.text)
                    self.assertEqual(set(result.json()), {"text"})
                    text = "".join(result.json()["text"].split())
                    self.assertIn("我在学习画船", text)
                    self.assertIn("Friday2026", text)
                    self.assertEqual(result.headers["Cache-Control"], "no-store")


if __name__ == "__main__":
    unittest.main()
