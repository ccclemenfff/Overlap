"""Synthetic controls for the archive replay. The long image check uses optional OCR."""
from io import BytesIO
import os
from pathlib import Path
from unittest import TestCase, mock, skipUnless

from personal_agent.context import InputIssue
from personal_agent.reports import parse_external_profile
from personal_agent.test_screenshot_ocr import HAS_OCR


class ArchiveControls(TestCase):
    def test_distinguish_question_answer_correction_and_third_party(self):
        raw = ("用户：我的习惯是什么？\n助手：你想找人帮你记下路线。\n"
               "用户：这句不对，我走完才自己画。\n朋友说：我希望有人带路。")
        _, items = parse_external_profile(raw, None, None, "screenshot")
        self.assertEqual([i.external_speaker for i in items], ["model", "author", "quoted"])
        for item in items:
            self.assertIn(item.external_quote, raw)
            self.assertFalse(item.confirmed or item.match_allowed)
            self.assertEqual(item.intent, "none")

    def test_controls_are_omitted_and_unlabelled_text_stays_unattributed(self):
        with self.assertRaises(InputIssue):
            parse_external_profile("已关注\n分享\n收藏\n复制链接", None, None, "screenshot")
        _, items = parse_external_profile("这周试着用手写路牌。", None, None, "text")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].external_speaker, "unknown")

    @skipUnless(HAS_OCR, "optional offline OCR dependencies")
    def test_top_middle_bottom_of_tall_phone_image(self):
        from PIL import Image, ImageDraw, ImageFont
        from personal_agent.screenshot_ocr import _recognize

        fonts = [os.getenv("OVERLAP_OCR_TEST_FONT"), "C:/Windows/Fonts/msyh.ttc",
                 "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/System/Library/Fonts/PingFang.ttc"]
        font_path = next((p for p in fonts if p and Path(p).is_file()), None)
        if not font_path:
            self.skipTest("Set OVERLAP_OCR_TEST_FONT to a Chinese font")
        image = Image.new("RGB", (1170, 7200), "white")
        font = ImageFont.truetype(font_path, 42)
        lines = ["我想试试下雨前画完招牌。", "周六会经过老车站。", "我会把结果写在便签上。"]
        draw = ImageDraw.Draw(image)
        for y, text in zip((60, 3570, 7030), lines):
            draw.text((40, y), text, font=font, fill="black")
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        with mock.patch("socket.socket.connect", side_effect=AssertionError("offline OCR")):
            recognized = _recognize(bytearray(buffer.getvalue()), "PNG")
        for text in lines:
            self.assertIn(text.rstrip("。"), recognized)
