"""Rebuild the phone's fictional, anonymous previews with the repository engines."""
import json
import sys
from pathlib import Path

MOBILE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MOBILE.parent))
from connection_discovery import discover
from personal_agent.context import extract, sentence

DAY = "2026-12-06"
OPEN = "我愿意在本周末和新朋友一起做一次街区声音散步。"
PEOPLE = {
    "A": ("林禾", "我喜欢用速写留下街巷里的细节。", "我正在为一本街区小志收集声音，想学着辨认环境里的不同声部。", "我这段时间更想独自散步，暂时不想认识新人。", "想为街区小志收集环境声音", "explore"),
    "B": ("周野", "我习惯带着录音笔散步。", "我在整理一组街区声音，愿意带第一次采集声音的人听一听。", OPEN, "愿意带初学者尝试街区声音采集", "host"),
    "C": ("苏遥", "我也喜欢记录街区声音。", "我有多年户外录音的经验。", "我明确不想认识新人。", "熟悉街区声音采集", "host"),
}


def snapshot(uid, willing):
    _, _, _, _, preview, role = PEOPLE[uid]
    source = dict(source_ref="demo.report", confirmed=True, read=True, match=True, confirmed_on=DAY)
    return dict(user_id=uid, version="v2" if willing else "v1",
                policy=dict(enabled=True, excluded_scenes=[] if willing else ["exploration"],
                            excluded_topics=[], blocked_users=[], source_ref="demo.intent"),
                facts=[dict(**source, id="walk", key="soundwalk", role=role, detail=preview, preview=preview)],
                invitations=[dict(**source, id="weekend", topics=["soundwalk"], channel="walk",
                                  scene="exploration", window=dict(start=DAY, end=DAY), detail=OPEN)])


def build():
    profiles = {}
    for uid in ("A", "B"):
        name, *_, preview, role = PEOPLE[uid]
        lines = list(PEOPLE[uid][1:4])
        profiles[uid] = dict(name=name, report="\n".join(lines), lines=[
            sentence(extract(line, "supplement")[0]) for line in lines
        ], excerpt=preview)
    def evaluate(a_open):
        return discover(dict(as_of=DAY, contexts=[snapshot("A", a_open), snapshot("B", True),
                                                   snapshot("C", False)])).opportunities
    ready = evaluate(True)
    opportunity = next(op for op in ready if op.users == ("A", "B") and op.decision == "Recommend")
    assert all(op.decision == "Skip" for op in ready if "C" in op.users)
    assert all(op.decision == "Skip" for op in evaluate(False))
    return dict(profiles=profiles, opened=sentence(extract(OPEN, "supplement")[0]),
                comment=OPEN, preview=opportunity.preview_for, day=DAY,
                counterexample=dict(interest="街区声音采集", intent=PEOPLE["C"][3], decision="Skip"))


if __name__ == "__main__":
    (MOBILE / "src").mkdir(exist_ok=True)
    (MOBILE / "src/demo.json").write_text(json.dumps(build(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
