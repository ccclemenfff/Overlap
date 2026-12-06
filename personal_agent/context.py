"""Internal context types and conservative, source-backed text extraction."""
from __future__ import annotations

import re
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

Source = Literal["report", "external_profile", "conversation", "supplement", "sentence_comment", "overall_comment"]
Kind = Literal["fact", "tendency", "inference"]
Horizon = Literal["long_term", "recent", "past", "unspecified"]
Intent = Literal["none", "seek", "avoid", "exclude", "explore", "only"]
Category = Literal["import", "fact_correction", "preference_adjustment", "matching_scope",
                   "data_deletion", "future_exploration", "confirmation", "permission"]
MAX_BYTES = 256 * 1024


class InputIssue(ValueError):
    pass


class Item(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(default_factory=lambda: uuid4().hex)
    text: str
    evidence: str
    source: Source
    source_hint: str = ""
    kind: Kind
    horizon: Horizon
    time_hint: str = ""
    intent: Intent = "none"
    confirmed: bool = False
    match_allowed: bool = False
    binding: dict | None = None  # Optional user-reviewed fields for the discovery adapter.
    report_id: str | None = None  # Private provenance, excluded from discovery projections.
    external_quote: str | None = None  # Private original wording survives a participant's rewrite.
    external_speaker: Literal["author", "model", "quoted", "unknown"] | None = None
    external_marker: str = ""  # The explicit turn marker in the reviewed text, including punctuation.

    @property
    def quoted_context_only(self) -> bool:
        return self.external_speaker == "quoted" and self.source == "external_profile"


class Change(BaseModel):
    category: Category
    item_id: str
    after: Item | None


def validate_text(text: str, limit: int = MAX_BYTES) -> str:
    if len(text.encode("utf-8")) > limit:
        raise InputIssue(f"输入超过 {limit} 字节，请分段导入。")
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffd]", text):
        raise InputIssue("内容含有无效字符，请使用 UTF-8 文本。")
    text = text.lstrip("\ufeff").strip()
    if not text:
        raise InputIssue("请输入文字或选择文件。")
    return text


def horizon(text: str) -> Horizon:
    if re.search(r"近期|最近|目前|这周|本周|这次|这阵子|这段时间|暂时|正在|当下|currently|recently", text, re.I):
        return "recent"
    if re.search(r"曾经|以前|过去|曾在|当时|去年|previously|used to", text, re.I):
        return "past"
    if re.search(r"长期|一直|多年来|多年|每周|每年|自小|for years|long.term", text, re.I):
        return "long_term"
    return "unspecified"


def social_intent(text: str) -> Intent:
    if re.search(r"不是不|并非不", text):
        return "none"
    if re.search(r"不代表.{0,12}(希望|想).{0,8}(社交|认识|推荐|匹配)|不想一直.{0,10}(围绕|停留|局限)", text):
        return "avoid"
    if re.search(r"(只允许|仅限|只想认识|只用.+匹配|只匹配|只推荐|仅匹配|只接受)", text):
        return "only"
    if re.search(r"别(?:再)?(?:给我)?推荐|(不想|不希望|不要|不愿|排除|拒绝|避免).{0,20}(匹配|推荐|社交|围绕|合作伙伴|认识)|不参与匹配|不用于匹配", text):
        return "exclude"
    if re.search(r"(不想|不希望|不愿).{0,15}(圈子|圈里|圈内|话题|为主)", text):
        return "avoid"
    if re.search(r"(想|希望|打算|愿意|尝试).{0,8}(探索|尝试|接触新|体验新)|拓展.{0,8}(领域|生活圈)", text):
        return "explore"
    if re.search(r"(希望|想|愿意|寻找|期待).{0,12}(认识|结识|交流|一起|伙伴|搭子|接触.{0,5}人)", text):
        return "seek"
    return "none"


def evidence_kind(text: str, label: str, source: Source) -> Kind:
    if source == "report":
        reported_kind = {"本人明确表达": "fact", "多次表现出的倾向": "tendency", "AI 推测": "inference"}.get(label)
        if reported_kind:
            return reported_kind
    if re.search(r"推测|可能|似乎|也许|猜测|好像|不确定|perhaps|might", label + text, re.I):
        return "inference"
    if re.search(r"倾向|往往|通常|习惯于|tends to", label + text, re.I):
        return "tendency"
    if source != "report" or re.search(r"本人明确|自述|用户明确|事实|self.report", label, re.I):
        return "fact"
    return "inference"


def item_from(text: str, source: Source, label: str = "", hint: str = "", when: str = "") -> Item:
    kind = evidence_kind(text, label, source)
    return Item(text=text, evidence=text, source=source, source_hint=hint, time_hint=when,
                kind=kind, horizon=horizon(when) if when and horizon(when) != "unspecified"
                else horizon(text), intent="none" if kind == "inference" else social_intent(text))


def sentence(item: Item) -> str:
    if item.external_quote:
        if item.quoted_context_only:
            return f"材料引用他人的话：「{item.text}」"
        label = "你认可的自我描述" if item.confirmed else "待核对摘录"
        return f"{label}：「{item.text}」"
    body = item.text.rstrip("。.!！")
    if re.match(r"^我(?!们)", body):
        body = "你" + body[1:]
    if item.time_hint and item.time_hint not in body and item.time_hint not in ("未知", "未说明"):
        body = f"{body}（{item.time_hint}）"
    if item.kind == "inference":
        if item.confirmed:
            return f"你已核对这条先前的推测：「{body}」。"
        return f"材料中有一条待核实的判断：「{body}」。"
    if item.kind == "tendency":
        return f"从已有记录看，这是一种倾向：「{body}」。"
    if re.match(r"^(你|近期|最近|目前|长期|过去|曾经|希望|想|不想|不希望|暂时)", body):
        return body + "。"
    return f"你提到「{body}」。" if item.source != "report" else f"报告记载「{body}」。"


ROLE = re.compile(r"^(?:#{1,6}\s*)?(?:\*{1,2})?(用户|本人|我|user|human|助手|助理|assistant|AI|ChatGPT|Claude|Gemini|DeepSeek|system|系统|tool|工具)(?:\*{1,2})?\s*(?:[：:]\s*\**\s*|$)", re.I)
PRIVATE_SECTION = re.compile(r"授权|信息使用边界|来源说明|资料来源|资料范围|信息来源|参考资料|示例|免责声明|数据来源|报告范围|coverage|permissions?|sources?|examples?", re.I)
OTHER_PERSON = r"(?:同事|朋友|同学|导师|家人|姐姐|妹妹|哥哥|弟弟|父母|父亲|母亲|伴侣|室友)"


def import_text(raw: str) -> str:
    text = validate_text(raw)
    wrapped = re.fullmatch(r"(\x60{3,}|~{3,})(?:markdown|md|text|txt)?[ \t]*\r?\n([\s\S]*?)\r?\n\1", text, re.I)
    if wrapped:
        return validate_text(wrapped[2])
    return text


def belongs_to_other_person(text: str) -> bool:
    # Cover both subject-first sentences and Chinese focus constructions (“做…的是…”).
    return bool(re.search(r"^(?:我的?" + OTHER_PERSON + r"|他人|对方).{0,30}(喜欢|想|希望|擅长|是|负责|曾经|正在)", text)
                or re.search(r"(?:的是|来自|由)我的?" + OTHER_PERSON, text))


def source_lines(raw: str, source: Source):
    """Discard transcript responses, fenced examples, metadata and permission declarations."""
    lines = import_text(raw).splitlines()
    has_roles = source == "conversation" and any(ROLE.match(x.strip()) for x in lines)
    speaker_ok = not has_roles
    headings: list[tuple[int, str]] = []
    fence = ""
    for line in lines:
        line = line.strip()
        if line.startswith(("\x60\x60\x60", "~~~")):
            marker = line[:3]
            if not fence or marker == fence:
                fence = "" if fence else marker
            continue
        if fence or not line or line.startswith(">"):
            continue
        role = ROLE.match(line) if has_roles else None
        if role:
            speaker_ok = role[1].lower() in ("用户", "本人", "我", "user", "human")
            line = line[role.end():].strip()
            headings.clear()
        if not speaker_ok or not line:
            continue
        heading = re.fullmatch(r"(#{1,6})\s+(.+)", line)
        if heading:
            level = len(heading[1])
            headings = [(i, t) for i, t in headings if i < level]
            headings.append((level, heading[2]))
            continue
        if any(PRIVATE_SECTION.search(t) for _, t in headings):
            continue
        if re.fullmatch(r"\*\*[^*]+\*\*[：:]?", line):
            continue
        line = re.sub(r"^(?:[-*+]\s+|\d+[.)、]\s*)", "", line).replace("**", "").strip()
        if line:
            yield line, " / ".join(t for _, t in headings), has_roles


def extract(raw: str, source: Source) -> list[Item]:
    result = []
    seen = set()
    for line, heading, attributed in source_lines(raw, source):
        cells = [c.strip() for c in re.split(r"[|｜]", line.strip("|｜"))]
        if len(cells) >= 2:
            if not cells[0] or re.fullmatch(r"[-:\s]+", cells[0]) or cells[0] in ("内容", "线索", "描述", "项目"):
                continue
            body, label, hint, when = (cells + [""] * 3)[:4]
            candidates = [item_from(body, source, label, hint or heading, when)]
        else:
            parts = re.split(r"(?<=[。！？!?])\s*|(?<=\.)\s+(?=[A-Z])", line)
            candidates = [item_from(p.strip(), source, heading, heading) for p in parts]
        for item in candidates:
            value = item.text.strip().rstrip("。.!！")
            if value in seen or len(value) < 3 or not re.search(r"[^\W\d_]", value):
                continue
            if re.search(r"[？?]$|^(例如|比如|举例|假设|未说明|未授权|暂无|请你|请帮我|没有明确|尚未明确|不详)", item.text):
                continue
            # An unlabelled conversation can also contain other people's statements.
            if source == "conversation" and not attributed and not re.search(r"我|本人|\bI\b|\bmy\b", item.text, re.I):
                continue
            if belongs_to_other_person(value):
                continue
            if len(item.text) > 1600:
                raise InputIssue("单条线索过长，请用句号或换行拆分后导入。")
            seen.add(value)
            result.append(item)
    if not result:
        raise InputIssue("没有可核对的个人陈述。请提供报告正文、标有发言人的会话或个人补充。")
    if len(result) > 300:
        raise InputIssue("本次线索超过 300 条，请分批导入。")
    return result

