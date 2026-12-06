from pathlib import Path
import re
import unittest

from connection_discovery.examples.report_corpus.replay import ROOT, read_reports, replay
from personal_agent.projection import build_snapshot
from personal_agent.reports import explicit_intents, parse_report, sections

HEADINGS = ["资料范围", "你目前对我的理解", "有依据的个人线索", "我期待的连接", "信息使用边界"]
KINDS = {"本人明确表达": "fact", "多次表现出的倾向": "tendency", "AI 推测": "inference"}
PRIVATE = Path(__file__).resolve().parents[1] / ".state/private/report-reference.md"


class ReportCorpusTests(unittest.TestCase):
    def test_source_backed_reports_use_the_importer(self):
        parsed = read_reports()
        self.assertEqual(len(parsed), 8)
        for uid, items in parsed.items():
            with self.subTest(uid=uid):
                raw = (ROOT / "reports" / (uid + ".md")).read_text(encoding="utf-8")
                materials = (ROOT / "sources" / (uid + ".md")).read_text(encoding="utf-8")
                fields = sections(raw)
                self.assertEqual(list(fields), HEADINGS)
                for line in fields["有依据的个人线索"].splitlines():
                    if not line.strip():
                        continue
                    content, kind, source, when = line.removeprefix("- ").split("｜")
                    references = re.findall(r"\bS\d+", source)
                    self.assertTrue(references)
                    for ref in references:
                        self.assertIn(f"## {ref} ", materials)
                    self.assertTrue(any(i.text == content and i.kind == KINDS[kind] and
                                        i.time_hint == when and i.source_hint == source for i in items))
                self.assertFalse(any(i.confirmed or i.match_allowed for i in items))

    def test_rich_profiles_with_no_current_invitation(self):
        people = read_reports()
        for uid in ["gao-lan", "peng-yue", "zhao-lan", "zhuang-yue"]:
            items = people[uid]
            self.assertGreaterEqual(len(items), 6)
            self.assertFalse(any(i.intent != "none" for i in items))
        old, = [i for i in people["gao-lan"] if i.source_hint == "我期待的连接"]
        self.assertEqual((old.intent, old.horizon), ("none", "past"))
        self.assertIn("未说明", old.text)

    def test_window_and_scope_stay_with_the_statement(self):
        people = read_reports()
        for uid, qualifier in [("gu-qiao", "找出街景再约"), ("shao-ling", "日期未定")]:
            active, = [i for i in people[uid] if i.intent == "seek"]
            self.assertIn(qualifier, active.text)
        scoped, = explicit_intents("**明确排除的匹配方向**\n这次不接受收费展位。此限制仅适用于市集。")
        self.assertEqual(scoped.intent, "exclude")
        self.assertIn("仅适用于市集", scoped.evidence)

    def test_description_is_not_a_personal_invitation(self):
        raw = """## 有依据的个人线索
- 在课程产品设计中，希望用户一起认识愿意讨论的人。｜本人明确表达｜课程构想｜近期
- 我不希望推荐生意伙伴。｜本人明确表达｜个人设置｜本月
## 我期待的连接
**想认识或一起做什么**
当前希望一起练习的对象：未说明。
**明确排除的匹配方向**
此前独自参展的决定不能直接视为当前社交意愿。
"""
        _, items = parse_report(raw, None, None, False)
        self.assertEqual([i.intent for i in items], ["none", "exclude"])

    def test_discovery_replay(self):
        result = replay()
        self.assertEqual((result["pairs"], result["import_decisions"]), (28, {"Skip": 28}))
        # Independent vocabulary is an open discovery benchmark. Only the
        # controlled, explicitly aligned run has a mandated positive outcome.
        self.assertEqual(result["aligned_before_window"], ["Defer", "future_window"])
        self.assertEqual(result["aligned_in_window"], ["Recommend", "supported_now"])

    @unittest.skipUnless(PRIVATE.is_file(), "optional local-only reference")
    def test_private_reference_locally_without_matching(self):
        raw = PRIVATE.read_text(encoding="utf-8-sig")
        self.assertTrue(list(sections(raw)) == HEADINGS)
        _, items = parse_report(raw, None, None, False)
        self.assertTrue(bool(items) and not any(i.confirmed or i.match_allowed for i in items))
        self.assertFalse(any(i.intent in ("seek", "explore") for i in items))
        self.assertFalse(build_snapshot("private-reference", 1, items, {}, {}).view.policy.enabled)
