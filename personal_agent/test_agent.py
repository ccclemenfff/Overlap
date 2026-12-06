"""Personal Agent API and consumer contract regression tests; all data is fictional."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from . import model
from .api import CurrentSnapshot, Owner, app, get_approved_previews, get_owner, get_store
from .storage import Conflict, Store


REPORT = """# 我的个人上下文
## 资料范围
今年春季到秋季的实验笔记摘要，未覆盖其他会话。
## 你目前对我的理解
你长期从事水质监测，最近在准备一场展览。
## 有依据的个人线索
- 我长期从事水质监测｜本人明确表达｜实验笔记｜长期
- 我通常偏好独立整理样本｜多次表现出的倾向｜采样记录｜过去两年
- 你可能喜欢策展｜AI 推测｜展览筹备｜最近
## 我期待的连接
**想认识或一起做什么**
希望认识不同领域的人。
**明确排除的匹配方向**
未说明
## 信息使用边界
**允许读取什么**
仅这份报告
**允许用什么发现连接**
未授权
**允许向对方披露什么**
未授权
"""
API = "/api/personal-agent/"


class AgentTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Store(Path(tmp.name) / "context.sqlite3")
        self.owner = "alice"
        self.addCleanup(app.dependency_overrides.update, app.dependency_overrides.copy())
        app.dependency_overrides[get_store] = lambda: self.repo
        app.dependency_overrides[get_owner] = lambda: self.owner
        self.addCleanup(app.dependency_overrides.clear)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def get(self, path):
        return self.client.get(API + path).json()

    def post(self, path, body, status=200):
        response = self.client.post(API + path, json=body)
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def report(self):
        return self.post("reports/preview", {"text": REPORT, "version": 0,
            "read_allowed": True, "source_label": "手选材料", "filename": "我的报告.md"})

    def commit(self, draft):
        return self.post("commit", {"draft_id": draft["draft_id"], "selected": [x["item_id"] for x in draft["changes"]]})

    def supplement(self, text):
        return self.commit(self.post("imports/preview", {"source": "supplement", "text": text,
            "version": self.get("profile")["version"]}))

    def feedback(self, text, item=None):
        return self.post("feedback/preview", {"text": text, "target_id": item, "version": self.get("profile")["version"]})

    def grant(self, item, binding=None, allowed=True):
        res = self.client.put(API + "items/" + item + "/review", json={"confirmed":True, "match_allowed":allowed,
            "version":self.get("profile")["version"], "binding":binding})
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def test_report_time_notes_do_not_become_directions(self):
        report = REPORT.replace("希望认识不同领域的人。", """时间未知。
我希望认识一起写短诗的人。具体日期未知，无法确认这段安排现在是否仍有效。
在周末工坊碰面时我愿意聊两句。原对话日期未知，不能视为当前仍有效的邀约。
你没有明确表示想组团。
时间尚不确定，但我想认识木工师傅。
具体日期未知，但不要给我推荐收费课程。""").replace("未说明\n## 信息使用边界",
            "具体日期未知。\n不想被推荐到竞赛群。这些限制仅针对该场景。\n## 信息使用边界")
        draft = self.post("reports/preview", {"text":report, "version":0, "read_allowed":True})
        items = [c["after"] for c in draft["changes"] if c["after"]["source_hint"] == "我期待的连接"]
        self.assertEqual([(i["text"], i["intent"]) for i in items], [
            ("时间未知。", "none"),
            ("我希望认识一起写短诗的人。具体日期未知，无法确认这段安排现在是否仍有效。", "seek"),
            ("在周末工坊碰面时我愿意聊两句。原对话日期未知，不能视为当前仍有效的邀约。", "seek"),
            ("你没有明确表示想组团。", "none"),
            ("时间尚不确定，但我想认识木工师傅。", "seek"),
            ("具体日期未知，但不要给我推荐收费课程。", "exclude"),
            ("具体日期未知。", "none"),
            ("不想被推荐到竞赛群。这些限制仅针对该场景。", "exclude"),
        ])
        self.assertTrue(all(i["evidence"] == i["text"] for i in items))

    def test_five_sections_review_and_revision_before_publication(self):
        d = self.report()
        self.assertEqual(len(d["sentences"]), 4)
        self.assertEqual(self.get("profile")["reports"], [])
        self.assertIn("春季", d["report"]["scope"])
        self.assertIn("允许向对方披露什么", d["report"]["boundaries"])
        self.assertEqual([c["after"]["kind"] for c in d["changes"][:3]], ["fact","tendency","inference"])
        self.assertEqual(d["changes"][0]["after"]["source_hint"], "实验笔记")
        self.assertEqual(d["changes"][0]["after"]["time_hint"], "长期")
        self.assertEqual(d["changes"][2]["after"]["horizon"], "recent")
        old_id = d["draft_id"]
        revise = lambda draft, **body: self.post(f"reports/{draft['draft_id']}/feedback", body)
        ambiguous = revise(d, text="不太对")
        self.assertTrue(ambiguous["question"])
        d = revise(d, text="我希望尝试陶艺", target_id=d["changes"][0]["item_id"])
        self.assertEqual(self.get("profile")["version"], 0)
        self.post("commit", {"draft_id":old_id,"selected":[d["changes"][0]["item_id"]]}, 409)
        d = revise(d, text="删除这一条", target_id=d["changes"][2]["item_id"])
        result = self.commit(d)
        self.assertEqual(result["version"], 1)
        self.assertEqual(len(result["reports"]), 1)
        self.assertEqual(result["reports"][0]["id"], result["items"][-1]["report_id"])
        self.assertNotIn("可能喜欢策展", result["description"])
        self.assertFalse(any(i["match_allowed"] for i in result["items"]))
        self.assertFalse(result["items"][0]["confirmed"])
        self.assertTrue(result["items"][-1]["confirmed"])
        self.assertTrue(any(h["source"]=="sentence_comment" for h in self.get("versions")))
        self.assertFalse(self.get("discovery")["matching_ready"])

    def test_read_consent_discard_and_foreign_draft(self):
        for value in (None, False, "true"):
            self.post("reports/preview", {"version":0, "text":REPORT, "read_allowed":value}, 422)
        d = self.report()
        self.owner = "bob"
        self.post("commit", {"draft_id":d["draft_id"],"selected":[d["changes"][0]["item_id"]]},409)
        self.assertEqual(self.client.delete(API + "reports/" + d["draft_id"]).status_code,204)
        self.owner = "alice"
        self.assertEqual(self.client.delete(API + "reports/" + d["draft_id"]).status_code,204)
        self.post("reports/"+d["draft_id"]+"/feedback", {"text":"删除这条"},409)
        self.assertEqual(self.get("versions"),[])

    def test_file_and_input_validation(self):
        url = API+"imports/file"
        args = {"version":0,"source":"report","filename":"上下文.MD"}
        res = self.client.post(url,params=args,content=("\ufeff"+REPORT).encode())
        self.assertEqual(res.status_code,200,res.text)
        self.assertEqual(res.json()["report"]["filename"],"上下文.MD")
        for data in (b"\xff\xff",b"binary\x00",b" "*(256*1024+1),b""):
            self.assertEqual(self.client.post(url, params=args,content=data).status_code,422)
        self.assertEqual(self.client.post(url,params={**args,"filename":"x.pdf"},content=b"txt").status_code,422)
        for text in ("# 只有标题", "## 有依据的个人线索\n- 项目线索｜本人明确表达｜三列"):
            self.post("imports/preview", {"version":0,"source":"report","text":text},422)

    def test_no_fixed_template_or_assistant_attribution(self):
        profile=self.commit(self.post("imports/preview", {"source":"conversation","version":0,
            "text":"用户：最近在编曲。\nAssistant: 我擅长小提琴。\n我喜欢上台演奏。\nUser: 我喜欢听室内乐。"}))
        self.assertEqual(len(profile["items"]),2)
        self.assertNotIn("小提琴",profile["description"])
        d=self.post("reports/preview", {"version":1,"read_allowed":True,"text":"### 从园艺说起\n你似乎在学育苗。"})
        self.assertEqual(d["changes"][0]["after"]["kind"],"inference")

    def test_scoped_social_feedback_preserves_skill_and_rechecks_opportunities(self):
        p=self.supplement("我擅长科研实验设计。")
        old=p["items"][0]
        self.grant(old["id"], {"role":"skill","key":"experiment_design"})
        d=self.feedback("我确实长期做科研，但最近不希望社交围绕科研展开。",old["id"])
        profile=self.commit(d)
        self.assertEqual(profile["items"][0]["text"],old["text"])
        new=profile["items"][-1]
        self.assertEqual((new["intent"],new["horizon"]),("exclude","recent"))
        self.assertFalse(self.get("discovery/context-view")["policy"]["enabled"])
        e=self.get("discovery/changes?after=2")
        self.assertTrue(e[0]["reevaluate_user"])
        self.assertIn(new["id"],e[0]["item_ids"])
        self.grant(new["id"],{"excluded_topics":["experiment_design"]})
        view=self.get("discovery/context-view")
        self.assertEqual(view["policy"]["excluded_topics"],["experiment_design"])
        self.assertEqual(view["facts"][0]["id"],old["id"])

    def test_overall_feedback_clarification_and_five_categories(self):
        p=self.supplement("我是一名研究助理。"); item=p["items"][0]["id"]
        d=self.feedback("我希望多认识一些不同领域的人，不想一直停留在技术圈子里。")
        self.assertEqual([c["after"]["intent"] for c in d["changes"]],["seek","avoid"])
        self.commit(d)
        self.assertTrue(self.feedback("不太对",item)["question"])
        d=self.feedback("我其实是一名设计师",item)
        self.assertEqual(d["changes"][0]["category"],"fact_correction");self.commit(d)
        self.grant(item,{"role":"skill","key":"design"})
        d=self.feedback("不要用这条资料参与匹配",item)
        self.assertEqual(d["changes"][0]["category"],"matching_scope");self.commit(d)
        self.assertFalse(self.repo.read("alice")[1][0].match_allowed)
        d=self.feedback("我想探索木工");self.assertEqual(d["changes"][0]["category"],"future_exploration")
        self.commit(d)
        self.assertEqual(self.feedback("请删除这条",item)["changes"][0]["category"],"data_deletion")

    def test_deletion_erases_version_payloads_and_stale_drafts(self):
        p=self.supplement("我曾在桦树林记录鸟鸣。"); item=p["items"][0]["id"]
        older=self.feedback("我最近正在整理录音",item)
        self.commit(self.feedback("删除这条记录",item))
        self.post("commit",{"draft_id":older["draft_id"],"selected":[item]},409)
        self.assertEqual(self.get("profile")["items"],[])
        hist=self.get("versions")
        self.assertTrue(all(r["redacted"] and not r["before"] and not r["after"] for r in hist))
        self.assertNotIn("桦树林",json.dumps(hist,ensure_ascii=False))
        self.assertEqual(Store(self.repo.path).read("alice")[0],2)

    def test_version_race_has_exactly_one_winner(self):
        from concurrent.futures import ThreadPoolExecutor
        from .storage import Conflict
        drafts=[self.post("imports/preview",{"version":0,"source":"supplement","text":t})
                for t in ("我喜欢远足。","我喜欢烘焙。")]
        def attempt(d):
            try:
                self.repo.commit(self.owner,d["draft_id"],[d["changes"][0]["item_id"]])
                return True
            except Conflict:
                return False
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(attempt,drafts)),1)
        self.assertEqual(len(self.get("versions")),1)

    def test_engine_accepts_authorized_view_without_raw_sources(self):
        from connection_discovery import ContextView, DiscoveryRequest, discover
        p=self.supplement("我擅长调色。")
        self.grant(p["items"][0]["id"], {"role":"skill","key":"color"})
        a=ContextView.model_validate(self.get("discovery/context-view"))
        self.assertIsNone(a.facts[0].preview)
        app.dependency_overrides[get_approved_previews] = lambda: {p["items"][0]["id"]: "愿意交流配色经验。"}
        self.assertEqual(self.get("discovery/context-view")["facts"][0]["preview"], "愿意交流配色经验。")
        del app.dependency_overrides[get_approved_previews]
        self.assertIsNone(self.get("discovery/context-view")["facts"][0]["preview"])
        self.assertNotIn('"evidence":',a.model_dump_json())
        self.owner="bob"
        self.assertFalse(self.get("discovery")["matching_ready"])
        b=ContextView.model_validate(self.get("discovery/context-view"))
        self.assertEqual(discover(DiscoveryRequest(as_of="2026-12-06",contexts=[a,b])).pair_count,1)

    def test_model_result_must_be_source_grounded(self):
        fake=model.Findings(findings=[model.Finding(index=0,quote="凭空出现",description="你热爱滑雪",
            kind="fact",horizon="long_term",intent="seek")])
        with patch.object(model,"enabled",return_value=True), patch.object(model,"complete",return_value=fake):
            self.post("imports/preview",{"source":"supplement","version":0,"text":"我喜欢画画。","use_model":True},502)
        self.assertEqual(self.get("profile")["version"],0)

    def test_compound_model_feedback_preserves_explicit_exclusion(self):
        p = self.supplement("我长期做河流水质监测。")
        target = p["items"][0]["id"]
        comment = "水质监测这段经历请保留。这阵子我想认识画插画的人，别给我推荐科研合作伙伴。"
        reply = model.Edits(edits=[model.Edit(operation="add", category="preference_adjustment",
            quote="这阵子我想认识画插画的人", description="你近期想认识插画创作者",
            kind="fact", horizon="recent", intent="seek")])
        with patch.object(model,"enabled",return_value=True), patch.object(model,"complete",return_value=reply):
            draft = self.post("feedback/preview", {"version":1,"target_id":target,"text":comment,"use_model":True})
        changes = draft["changes"]
        self.assertEqual([c["after"]["intent"] for c in changes], ["seek","exclude"])
        self.assertEqual(changes[1]["after"]["evidence"], "别给我推荐科研合作伙伴")
        self.assertNotIn(target, [c["item_id"] for c in changes])

    def test_negative_clause_cannot_be_flipped_or_revoke_experience(self):
        original = self.supplement("我长期从事科研。")["items"][0]
        self.grant(original["id"], {"role":"skill", "key":"research"})
        clause = "最近我不希望社交围绕科研展开"
        for op, category, intent, quote in [
            ("add", "preference_adjustment", "seek", "希望社交围绕科研展开"),
            ("replace", "fact_correction", "none", clause),
            ("revoke_matching", "matching_scope", "none", clause),
            ("add", "preference_adjustment", "exclude", clause),
        ]:
            with self.subTest(op=op, intent=intent):
                edit = model.Edit(operation=op, category=category, intent=intent, quote=quote,
                                  target_id=original["id"], description="你希望以科研合作为社交主题",
                                  kind="fact", horizon="long_term")
                with patch.object(model,"enabled",return_value=True), patch.object(model,"complete",return_value=model.Edits(edits=[edit])):
                    draft = self.post("feedback/preview", {"version":2, "target_id":original["id"],
                        "text":"我确实长期做科研，但" + clause + "。", "use_model":True})
                change, = draft["changes"]
                self.assertNotEqual(change["item_id"], original["id"])
                item = change["after"]
                self.assertEqual((item["text"],item["evidence"],item["intent"],item["horizon"]),
                                 (clause,clause,"exclude","recent"))
        profile = self.commit(draft)
        self.assertTrue(profile["items"][0]["match_allowed"])
        self.assertEqual(profile["items"][0]["text"], original["text"])
        self.assertTrue(self.repo.discovery_snapshot("alice").unresolved_restriction)
        self.grant(change["item_id"], {"excluded_topics":["research"]})
        view = self.get("discovery/context-view")
        self.assertEqual(view["policy"]["excluded_topics"], ["research"])
        self.assertEqual(view["invitations"], [])

    def test_ambiguous_social_negation_and_model_failure_do_not_publish(self):
        edit = model.Edit(operation="add", category="preference_adjustment", quote="不想认识科研同行",
                          description="排除科研同行",kind="fact", horizon="long_term",intent="exclude")
        body = {"version":0,"text":"我不是不想认识科研同行。","use_model":True}
        with patch.object(model,"enabled",return_value=True), patch.object(model,"complete",return_value=model.Edits(edits=[edit])):
            reply = self.post("feedback/preview", body)
            self.assertTrue(reply["question"])
            self.assertEqual(reply["changes"], [])
        with patch.object(model,"enabled",return_value=True), patch.object(model,"complete",side_effect=model.ModelIssue("模型响应超时")):
            self.post("feedback/preview", {**body, "text":"最近不要给我推荐科研合作"}, 502)
        self.assertEqual(self.get("profile")["version"], 0)
        self.assertEqual(self.get("versions"), [])

    def test_original_draft_can_be_retried_after_failed_model_feedback(self):
        original = self.report()
        route = "reports/" + original["draft_id"] + "/feedback"
        body = {"text":"最近不要给我推荐科研合作伙伴。","target_id":original["changes"][0]["item_id"],"use_model":True}
        with patch.object(model,"enabled",return_value=True), patch.object(model,"complete",side_effect=model.ModelIssue("模型服务响应超时")):
            self.post(route, body, 502)
        self.assertEqual(self.get("profile")["version"], 0)
        with patch.object(model,"enabled",return_value=True), patch.object(model,"complete",return_value=model.Edits(edits=[])):
            retry = self.post(route, body)
        self.assertEqual(retry["changes"][-1]["after"]["intent"], "exclude")
        self.assertEqual(self.get("versions"), [])
        self.assertEqual(self.commit(retry)["version"], 1)

    def test_model_proposal_preserves_provenance_and_uncertainty(self):
        from os import environ
        from unittest.mock import Mock
        upstream = Mock()
        upstream.json.return_value = {"choices":[{"message":{"content":json.dumps({"findings":[{
            "index":0, "quote":"你似乎在学修琴", "description":"你可能正在学习修琴",
            "kind":"fact", "horizon":"recent", "intent":"seek"}]}, ensure_ascii=False)}}]}
        with patch.dict(environ, {"OVERLAP_AGENT_MODEL":"test-model", "OVERLAP_AGENT_BASE_URL":"http://localhost/v1"}), patch.object(model.httpx, "post", return_value=upstream):
            draft = self.post("reports/preview", {"version":0, "text":"你似乎在学修琴。",
                              "read_allowed":True, "use_model":True})
        item = draft["changes"][0]["after"]
        self.assertEqual((item["kind"], item["intent"], item["evidence"]), ("inference","none","你似乎在学修琴"))
        self.assertEqual(draft["report"]["method"], "model")
        self.assertFalse(item["confirmed"])

    def test_report_model_cannot_drop_or_invert_an_explicit_limit(self):
        clause = "我最近不希望推荐科研伙伴"
        report = "## 有依据的个人线索\n- 我长期做科研｜本人明确表达｜工作手记｜长期\n- " + clause + "｜本人明确表达｜社交计划｜近期"
        fact = model.Finding(index=0, quote="我长期做科研", description="你长期做科研",
                             kind="fact", horizon="long_term", intent="none")
        inverted = model.Finding(index=1, quote="希望推荐科研伙伴", description="你想认识科研伙伴",
                                 kind="fact", horizon="long_term", intent="seek")
        for findings in ([fact], [fact,inverted]):
            with self.subTest(found=len(findings)), patch.object(model,"enabled",return_value=True), patch.object(
                    model,"complete",return_value=model.Findings(findings=findings)):
                draft = self.post("reports/preview", {"version":0,"text":report,"read_allowed":True,"use_model":True})
                items = [c["after"] for c in draft["changes"]]
                self.assertEqual([i["intent"] for i in items], ["none","exclude"])
                self.assertEqual((items[1]["text"], items[1]["horizon"]), (clause,"recent"))

    def test_revision_scoped_preview_resolution(self):
        p = self.supplement("我擅长吹制玻璃。")
        item_id = p["items"][0]["id"]
        binding = {"role":"skill","key":"glass"}
        self.grant(item_id, binding)
        approved = self.repo.discovery_snapshot("alice")
        # Fixture for a host resolver. The consent ledger is outside this module.
        excerpt = "愿意交流玻璃制作经验。"
        def resolver(owner: Owner, snapshot: CurrentSnapshot):
            if owner == "alice" and snapshot.fact_versions.get(item_id) == approved.fact_versions[item_id]:
                return {item_id: excerpt}
            return {}
        app.dependency_overrides[get_approved_previews] = resolver
        self.assertEqual(self.get("discovery/context-view")["facts"][0]["preview"], excerpt)
        self.supplement("我最近在收集海边声音。")
        self.assertEqual(self.get("discovery/context-view")["facts"][0]["preview"], excerpt)
        with self.assertRaises(Conflict):
            self.repo.engine_context("alice", {item_id: excerpt}, expected_version=approved.version)
        self.owner = "bob"
        self.assertEqual(self.get("discovery/context-view")["facts"], [])
        self.owner = "alice"
        self.commit(self.feedback("更正为：我会切割玻璃", item_id))
        self.grant(item_id, binding)
        self.assertIsNone(self.get("discovery/context-view")["facts"][0]["preview"])
        self.commit(self.feedback("请删除这条", item_id))
        self.assertNotIn(item_id, self.repo.discovery_snapshot("alice").fact_versions)

    def test_manual_source_merge_can_distinguish_empty_context_from_hard_limit(self):
        self.assertFalse(self.repo.discovery_snapshot("alice").unresolved_restriction)
        p = self.supplement("我不希望推荐工作合作伙伴。")
        self.assertTrue(self.repo.discovery_snapshot("alice").unresolved_restriction)
        self.grant(p["items"][0]["id"], {"excluded_scenes":["collaboration"]})
        snap = self.repo.discovery_snapshot("alice")
        self.assertFalse(snap.unresolved_restriction)
        self.assertFalse(snap.view.policy.enabled)
        self.assertEqual(snap.view.policy.excluded_scenes, ["collaboration"])

    def test_external_quotes_stay_private_until_selected(self):
        body = {"input_kind":"external_profile", "source_medium":"screenshot",
                "filename":r"C:\fake\片段.png", "source_label":"我选择的外部材料",
                "version":0, "read_allowed":True,
                "text":"你会把票根按颜色排好。你希望认识所有同路人。\n你以前每周都看星图。"}
        self.post("reports/preview", {**body, "read_allowed":False}, 422)
        with patch.object(model.httpx, "post", side_effect=AssertionError("unexpected model call")):
            self.post("reports/preview", {**body, "use_model":True}, 422)
            d = self.post("reports/preview", body)
            self.post("reports/" + d["draft_id"] + "/feedback", {"text":"改为绿色", "use_model":True}, 422)
        self.assertEqual(self.get("profile")["items"], [])
        self.assertEqual(d["report"]["filename"], "片段.png")
        self.assertEqual(d["report"]["source_medium"], "screenshot")
        items = [c["after"] for c in d["changes"]]
        self.assertEqual(len(items), 3)
        for i in items:
            self.assertEqual(i["source"], "external_profile")
            self.assertEqual(i["evidence"], i["external_quote"])
            self.assertEqual((i["kind"],i["intent"],i["horizon"]), ("inference","none","unspecified"))
            self.assertFalse(i["confirmed"] or i["match_allowed"])
        d = self.post("reports/" + d["draft_id"] + "/feedback", {
            "text":"改为：我喜欢把票根装在同一个盒子里", "target_id":items[0]["id"]})
        p = self.post("commit", {"draft_id":d["draft_id"], "selected":[items[0]["id"]]})
        self.assertEqual(len(p["items"]), 1)
        i = p["items"][0]
        self.assertEqual(i["text"], "我喜欢把票根装在同一个盒子里")
        self.assertEqual(i["external_quote"], items[0]["text"])
        self.assertTrue(i["confirmed"])
        self.assertFalse(i["match_allowed"])
        self.assertEqual(i["intent"], "none")
        self.assertNotIn("同路人", str(p) + str(self.get("versions")))
        self.assertNotIn("星图", str(p) + str(self.get("versions")))
        self.assertIn("你认可的自我描述", p["description"])
        self.assertEqual(self.get("discovery/context-view")["facts"], [])
        self.assertEqual(self.get("discovery")["social_intent"], [])
        self.grant(i["id"], {"role":"interest","key":"tickets"})
        view = self.get("discovery/context-view")
        self.assertEqual(view["facts"][0]["detail"], i["text"])
        self.assertNotIn("按颜色", str(view))
        self.assertIsNone(view["facts"][0]["preview"])

    def test_external_screenshot_soft_wraps_keep_exact_evidence_and_boundaries(self):
        source = "ChatGPT 5.2\n你习惯先把整个计划写在纸上，再根据实际\r\n  情况调整。\n\n单独的段落\n助手：另一段原话\n# 你偏爱纸笔"
        def parse(text, medium):
            result = self.post("reports/preview", {"input_kind":"external_profile","source_medium":medium,
                "text":text,"version":0,"read_allowed":True})
            return [c["after"] for c in result["changes"]]
        items = parse(source, "screenshot")
        self.assertEqual([i["text"] for i in items],
            ["你习惯先把整个计划写在纸上，再根据实际情况调整。","单独的段落","另一段原话","你偏爱纸笔"])
        self.assertIn("\r\n  ",items[0]["external_quote"])
        self.assertTrue(all(i["external_quote"] in source for i in items))
        self.assertEqual(parse("# 你偏爱纸笔", "text")[0]["text"], "你偏爱纸笔")
        self.assertEqual(len(parse("你偏爱纸笔\n你也试过裁书", "text")), 2)

    def test_mixed_speakers_survive_review_and_reread(self):
        source = ("**助手：** 你偏好清晨排练。\n用户：我更喜欢傍晚。\n"
                  "作者反驳：朋友说：「我在训练长跑。」\n\n我每周都练习。")
        draft = self.post("reports/preview", {"input_kind":"external_profile", "version":0,
            "text":source, "read_allowed":True})
        items = [change["after"] for change in draft["changes"]]
        self.assertEqual([(i["external_speaker"], i["external_marker"]) for i in items],
            [("model","**助手：**"), ("author","用户："), ("quoted","作者反驳：朋友说："), ("unknown","")])
        self.assertTrue(all(i["external_quote"] in source and not (i["match_allowed"] or i["confirmed"]) for i in items))
        quoted = items[2]
        self.assertEqual(quoted["external_quote"], "「我在训练长跑。」")
        ids = [items[1]["id"], quoted["id"]]
        self.post("commit", {"draft_id":draft["draft_id"], "selected":ids}, 422)
        self.assertEqual(self.get("profile")["version"], 0)
        self.assertEqual(self.get("profile")["reports"], [])
        draft = self.post("reports/" + draft["draft_id"] + "/feedback", {
            "target_id":quoted["id"], "text":"改为：我最近在学习修船。"})
        self.post("commit", {"draft_id":draft["draft_id"], "selected":ids})
        saved = {i["id"]:i for i in self.get("profile")["items"]}
        self.assertEqual(set(saved), set(ids))
        self.assertEqual(saved[ids[0]]["external_speaker"], "author")
        rewritten = saved[quoted["id"]]
        self.assertEqual(rewritten["text"], "我最近在学习修船。")
        self.assertEqual((rewritten["external_speaker"], rewritten["external_marker"], rewritten["external_quote"]),
                         ("quoted","作者反驳：朋友说：","「我在训练长跑。」"))
        self.assertTrue(all(i["confirmed"] and not i["match_allowed"] for i in saved.values()))
        self.assertEqual(self.get("discovery/context-view")["facts"], [])

    def test_marked_turns_and_ui_only_screens(self):
        form = {"input_kind":"external_profile", "source_medium":"screenshot", "version":0, "read_allowed":True}
        for controls in ["已关注/分享/收藏/复制链接", "已关注\n分享\n收藏\n复制链接", "已关注 分享｜收藏 复制链接"]:
            self.post("reports/preview", {**form, "text":controls}, 422)
        source = ("ChatGPT\n我喜欢收藏旧木盒。\n助手\n\n想记录\n这片云。\n"
                  "已关注 分享 收藏 复制链接\n用户：想记录这片云。\n\n某位发言者：\n我会分享故事。")
        draft = self.post("reports/preview", {**form, "text":source})
        self.assertEqual([(c["after"]["text"], c["after"]["external_speaker"], c["after"]["external_marker"])
                          for c in draft["changes"]], [
            ("我喜欢收藏旧木盒。","unknown",""), ("想记录这片云。","model","助手"),
            ("想记录这片云。","author","用户："), ("我会分享故事。","unknown","某位发言者：")])

    def test_legacy_external_item_has_neutral_attribution(self):
        from .context import Item, sentence
        item = Item.model_validate({"source":"external_profile", "text":"你习惯用纸笔。", "evidence":"你习惯用纸笔。",
            "source_hint":"外部 AI 原句", "kind":"inference", "horizon":"unspecified", "external_quote":"你习惯用纸笔。"})
        self.assertIsNone(item.external_speaker)
        self.assertEqual(sentence(item), "待核对摘录：「你习惯用纸笔。」")

    def test_inline_turn_keeps_attribution_on_following_line(self):
        source = "用户：我写短诗。 **助手**：你偏爱蓝色。\n你可能喜欢夜景。\n\n**作者**认为这些描述待核对。"
        draft = self.post("reports/preview", {"input_kind":"external_profile", "text":source,
            "version":0, "read_allowed":True})
        self.assertEqual([(c["after"]["external_quote"], c["after"]["external_speaker"]) for c in draft["changes"]],
            [("我写短诗。","author"), ("你偏爱蓝色。","model"), ("你可能喜欢夜景。","model"),
             ("**作者**认为这些描述待核对。","unknown")])

    def test_external_profile_does_not_inherit_existing_match_grant(self):
        baseline = self.commit(self.report())
        original = baseline["items"][2]
        p = self.grant(original["id"], {"role":"interest","key":"curation"})
        d = self.post("reports/preview", {"version":p["version"], "read_allowed":True,
            "input_kind":"external_profile", "text": original["text"]})
        p = self.commit(d)
        new = p["items"][-1]
        self.assertNotEqual(new["id"], original["id"])
        self.assertTrue(new["confirmed"])
        self.assertFalse(new["match_allowed"])
        self.assertEqual([f["id"] for f in self.get("discovery/context-view")["facts"]], [original["id"]])
        self.assertEqual(p["reports"][-1]["source_medium"], "text")

    def test_saved_external_material_is_filtered_before_model_feedback(self):
        normal = self.supplement("我最近在记录河道水位。")["items"][0]
        draft = self.post("reports/preview", {"input_kind":"external_profile", "read_allowed":True,
            "version":1, "text":"你习惯把当天最有趣的事记在票根背面。"})
        draft = self.post("reports/" + draft["draft_id"] + "/feedback", {"text":"我喜欢折纸"})
        p = self.commit(draft)
        private = [i for i in p["items"] if i["report_id"]]
        self.assertEqual(len(private), 2)
        form = {"version":p["version"],"text":"我最近开始记录水温。","use_model":True}
        with patch.object(model, "model_feedback", return_value=[]) as send:
            self.post("feedback/preview", form, 422)
            for i in private:
                self.post("feedback/preview", {**form, "target_id":i["id"]}, 422)
            send.assert_not_called()
            self.post("feedback/preview", {**form, "target_id":normal["id"]})
            _, sent_items, sent_target = send.call_args.args
            self.assertEqual([i.id for i in sent_items], [normal["id"]])
            self.assertEqual(sent_target.id, normal["id"])
        self.assertTrue(self.post("feedback/preview", {**form, "use_model":False})["changes"])

    def test_incomplete_model_settings_do_not_send_report(self):
        from os import environ
        with patch.dict(environ, {"OVERLAP_AGENT_MODEL":"only-a-name"}, clear=True), patch.object(model.httpx, "post") as send:
            self.assertFalse(self.get("profile")["model_available"])
            self.post("reports/preview", {"version":0, "read_allowed":True, "text":REPORT, "use_model":True}, 422)
            send.assert_not_called()

    def test_deepseek_platform_key_selects_official_endpoint_and_stays_server_side(self):
        from os import environ
        from unittest.mock import Mock
        result = Mock()
        result.json.return_value = {"choices":[{"message":{"content":'{"findings":[]}'}}]}
        with patch.dict(environ, {"OVERLAP_DEEPSEEK_API_KEY":"fictional-test-secret"}, clear=True):
            profile = self.get("profile")
            self.assertTrue(profile["model_available"])
            self.assertNotIn("fictional-test-secret", str(profile))
            with patch.object(model.httpx, "post", return_value=result) as send:
                model.complete("测试", {"text":"虚构材料"}, model.Findings)
                self.assertEqual(send.call_args.args, ("https://api.deepseek.com/chat/completions",))
                self.assertEqual(send.call_args.kwargs["json"]["model"], "deepseek-flash")
                self.assertEqual(send.call_args.kwargs["headers"]["Authorization"], "Bearer fictional-test-secret")
            with patch.dict(environ, {"OVERLAP_AGENT_MODEL":"alternate", "OVERLAP_AGENT_BASE_URL":"http://localhost/v1"}):
                self.assertEqual(model.configuration(), ("alternate","http://localhost/v1",""))

if __name__ == "__main__":
    unittest.main()

