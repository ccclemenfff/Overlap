"""Product inputs derived from the discovery team's ten fictional people."""
import json
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BASE = json.loads((ROOT / "connection_discovery/examples/cohort.json").read_text("utf-8"))
PEOPLE = {person["user_id"]: person for person in BASE["contexts"]}
DAY = BASE["as_of"]
NOW = datetime.fromisoformat(DAY).replace(hour=12, tzinfo=timezone.utc)

# Additional owner-supplied examples for report attribution and targeted correction.
PAST = "我曾经负责展厅印刷品校对。"
CORRECTED = "我能把展签改成边走边听的易读短句。"
THIRD_PARTY = "我的同事擅长水下录音。"
INDIRECT = "这份水下录音获奖的是我妹妹。"
TENDENCY = "我通常先听一遍导览再看文字。"
EXCLUDE = "我不希望按散步活动推荐伙伴。"
WORK = "我愿意与人一起交换混音和易读文案编辑。"


def fact(uid, fid):
    return next(f for f in PEOPLE[uid]["facts"] if f["id"] == fid)


def report(uid, *, initial=False, extra=()):
    """Full five-heading import text. A sparse user supplies no usable claims."""
    person = PEOPLE[uid]
    clues = []
    for f in person["facts"]:
        body = PAST if initial and (uid, f["id"]) == ("lin", "script") else f["detail"]
        label = "本人明确表达" if f["confirmed"] else "AI 推测"
        when = "过去" if body == PAST else "时间未知"
        clues.append(f"- {body}｜{label}｜{f['source_ref']}｜{when}")
    if uid == "lin":
        clues += [f"- {TENDENCY}｜多次表现出的倾向｜试听笔记｜长期",
                  f"- {THIRD_PARTY}｜本人明确表达｜同事介绍｜近期"]
    clues.extend(extra)
    intents = [WORK if uid in {"lin", "qiao"} and i["scene"] == "collaboration"
               else i["detail"] for i in person["invitations"]]
    exclusions = []
    if "collaboration" in person["policy"]["excluded_scenes"]:
        exclusions.append("我不希望推荐工作合作伙伴。")
    if until := person["policy"].get("pause_new_through"):
        exclusions.append(f"截至 {until}（含）暂停认识新人。")
    # Most narrative lines deliberately repeat an evidence row, as reports can do.
    narrative = next((line[2:].split("｜")[0] for line in clues), "未说明")
    return "\n".join(["## 资料范围", "虚构测试材料，来自本人核对的记录。",
                      "## 你目前对我的理解", narrative,
                      "## 有依据的个人线索", *clues, "## 我期待的连接",
                      "**想认识或一起做什么**", *(intents or ["未说明"]),
                      "**明确排除的匹配方向**", *(exclusions or ["未说明"]), "## 信息使用边界",
                      "允许读取、匹配及披露的范围以本次逐项授权为准。"])


def contact(uid):
    return f"{uid}@example.test"
