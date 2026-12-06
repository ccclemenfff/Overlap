"""Metadata and headings from Markdown; ordinary prose remains a supported input."""
from __future__ import annotations

import re
from pathlib import PureWindowsPath
from uuid import uuid4

from . import model
from .context import Change, InputIssue, Item, extract, import_text, item_from, social_intent
from .storage import now


HEADINGS = {"资料范围", "你目前对我的理解", "有依据的个人线索", "我期待的连接", "信息使用边界"}
# A timing annotation may precede an actual wish in the same sentence.
TIME_NOTE = re.compile(
    r"^[「“]?(?:(?:原|本次|该次)?(?:对话|聊天|记录|材料)(?:的)?)?"
    r"(?:具体|确切|起止|绝对)?(?:日期|时间)[：:\s]*(?:尚|仍|暂)?"
    r"(?:不确定|未知|不详|不明|未定|待定|未说明|未明确|未注明|未提供)[」”]?"
    r"(?:[，,；;。.!！]\s*|$)"
)
VALIDITY_NOTE = re.compile(
    r"(?:(?:无法|不能)确认(?:这段|该|上述|当时的)?(?:安排|计划|意愿)"
    r"(?:现在|目前|当前)?是否(?:仍然|仍)?(?:有效|适用)"
    r"|(?:不能|不可|不应)(?:视为|当作)(?:现在|目前|当前)?(?:仍然|仍)?(?:有效的)?(?:邀约|邀请|意愿))[。.]?"
)
EVIDENCE_NOTE = re.compile(
    r"(?:(?:你|我|用户|本人)?(?:没有|并未|未)(?:明确)?(?:表示|表达|提出)"
    r"(?:(?!但|不过|然而|而是|同时|另外)[^，,。；;！？!?])+"
    r"|这是(?:原|该次|当时的)(?:对话|聊天)中[^，,。；;！？!?]{0,32}表达的(?:期待|意愿|偏好))[。.]?"
)
SCOPE_NOTE = re.compile(
    r"(?:此|这[一项个些]?)(?:限制|意愿|边界)(?:仅|只)[^，,。；;！？!?]+"
    r"(?:[，,]不代表[^，,。；;！？!?]+)?[。.]?"
)


def sections(text):
    found: dict[str, list[str]] = {}
    active, depth, fence = None, 0, ""
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith(("\x60\x60\x60", "~~~")):
            if not fence or fence == line[:3]:
                fence = "" if fence else line[:3]
            continue
        if fence:
            continue
        heading = re.fullmatch(r"(#{1,6})\s+(.*?)\s*#*", line)
        label = (heading[2] if heading else line).strip("*：: ")
        if label in HEADINGS:
            active, depth = label, len(heading[1]) if heading else 0
            found.setdefault(active, [])
        elif heading and depth and len(heading[1]) <= depth:
            active = None
        elif active:
            found[active].append(raw)
    return {key: "\n".join(lines).strip() for key, lines in found.items()}


def explicit_intents(body) -> list[Item]:
    direction = None
    result = []
    for line in body.splitlines():
        clean = re.sub(r"^[\s#>*-]+", "", line).strip("*：: ")
        if clean in ("想认识或一起做什么", "明确排除的匹配方向"):
            direction = "seek" if clean.startswith("想") else "exclude"
            continue
        if not clean or re.match(r"^[「“]?(未说明|未明确|尚未说明|暂无|没有明确)|^无[。.]?$", clean):
            continue
        # An unanswered field and editorial cautions are not the person's wishes.
        if re.fullmatch(r"[^。！？：:]+[：:]\s*(未说明|尚未明确|未提及)[。.]?", clean):
            continue
        try:
            entries = extract(clean, "report")
        except InputIssue:
            # A short explicit topic under a direction (e.g. 科研) is still meaningful.
            if direction and re.fullmatch(r"[\u4e00-\u9fff]{2}", clean):
                entries = [item_from(clean, "report", "本人明确表达")]
            else:
                raise
        prior = None
        for item in entries:
            if re.search(r"(不能|不应|不可)(直接|自动)?(视为|理解为).{0,12}(意愿|偏好|限制|排除)", item.text):
                continue
            substance = TIME_NOTE.sub("", item.text, count=1)
            unknown_now = re.search(r"(当前|现在|目前)是否.{0,40}(未说明|待确认|未知)", substance)
            qualifier = re.match(
                r"等.+再约|[^，。；]{0,12}(日期|时间)(未定|待定)[。.]?$",
                substance,
            )
            explicit = social_intent(substance)
            context_only = (not substance or VALIDITY_NOTE.fullmatch(substance) or EVIDENCE_NOTE.fullmatch(substance)
                            or (SCOPE_NOTE.fullmatch(substance) and explicit == "none"))
            if unknown_now or qualifier or context_only:
                if not prior:
                    item.intent = "none"
                    item.source_hint = "我期待的连接"
                    result.append(item)
                    continue
                prior.text += item.text
                prior.evidence = prior.text
                if unknown_now:
                    prior.intent = "none"
                    if re.search(r"曾|当时|去年|过去", prior.text):
                        prior.horizon = "past"
                continue
            if not re.search(r"推测|可能|似乎|也许|不确定", substance):
                item.kind = "fact"
                if direction == "exclude":
                    item.intent = "exclude"
                elif direction and item.intent == "none":
                    item.intent = direction if explicit == "none" else explicit
            else:
                item.intent = "none"
            item.source_hint = "我期待的连接"
            result.append(item)
            prior = item
    return result


EXTERNAL_PREFIX = re.compile(r"^(?:#{1,6}\s+|>\s*|[-*+]\s+|\d+[.)、]\s*)+")
EXTERNAL_CHROME = re.compile(r"^(?:ChatGPT|Claude|Gemini|DeepSeek)(?:\s*[\d.]+)?$|^\d{1,2}:\d{2}$|^(?:抖音号|小红书号|微信号|用户ID)\s*[:：]", re.I)
CONTROL = r"(?:已关注|关注|分享|已收藏|收藏|已点赞|点赞|转发|复制链接)"
EXTERNAL_CONTROLS = re.compile(rf"{CONTROL}(?:[\s/／|｜、·,，]*{CONTROL})*")
SPEAKER = re.compile(
    r"(\*\*)?(?:(?P<author>作者|用户|本人|我|楼主|博主|user)(?:自述|回应|反驳|补充|回复|说)?"
    r"|(?P<model>助手|助理|模型|ChatGPT|Claude|Gemini|DeepSeek|AI|assistant)(?:回答|评价|回复|说)?"
    r"|(?P<quoted>(?:引述|引用|转述)(?:他人|别人)?|他人原话|他人|(?:朋友|同学|同事|读者|网友)(?:说|写道|原话)?)"
    r"|(?P<unknown>未注明|说话人未注明|来源不明))"
    r"(?(1)(?:\*\*(?:\s*[:：]|(?=\s*$))|[:：]\*\*)|(?:\s*[:：]|(?=\s*$)))\s*", re.I)
SPEAKER_HINT = {"author":"作者或用户自述", "model":"模型回答", "quoted":"引用他人", "unknown":"说话人未注明"}


def external_lines(text):
    # A pasted transcript can place the next labelled turn on the same physical line.
    for line in text.splitlines(keepends=True):
        start = 0
        for stop in re.finditer(r"[。！？.!?][”’」』]?[ \t]*", line):
            if SPEAKER.match(line, stop.end()):
                yield line[start:stop.end()]
                start = stop.end()
        yield line[start:]


def external_paragraphs(text, medium):
    # Keep offsets into the submitted transcript, including its original line breaks.
    start, end, offset = None, 0, 0
    speaker, marker = "unknown", ""
    emitted_body = False
    for physical in external_lines(text):
        line = physical.strip()
        first = offset + len(physical) - len(physical.lstrip())
        offset += len(physical)
        prefix = EXTERNAL_PREFIX.match(line)
        first += prefix.end() if prefix else 0
        visible = line[prefix.end():] if prefix else line
        chrome = EXTERNAL_CHROME.match(visible) or EXTERNAL_CONTROLS.fullmatch(visible)
        turn = None if chrome else SPEAKER.match(visible)
        # Preserve unrecognised labels in the quote itself; never inherit a preceding speaker.
        unrecognised_label = not turn and re.match(r"^[^：:\s]{1,24}[：:]", visible)
        boundary = not visible or chrome
        if start is not None and (medium == "text" or prefix or boundary or turn or unrecognised_label):
            yield text[start:end], speaker, marker
            start = None
        if turn:
            marker = turn[0].rstrip()
            speaker = turn.lastgroup
            first += turn.end()
            visible = visible[turn.end():]
            inner = SPEAKER.match(visible)
            if inner and inner.lastgroup == "quoted":
                marker = turn[0] + inner[0].rstrip()
                speaker = "quoted"
                first += inner.end()
                visible = visible[inner.end():]
            emitted_body = False
        elif boundary or unrecognised_label or (prefix and any(c in prefix[0] for c in ">#")):
            if visible or emitted_body:
                speaker, marker = "unknown", ""
            if boundary:
                continue
            if unrecognised_label and unrecognised_label.end() == len(visible):
                marker = visible
                emitted_body = False
                continue
        if not visible or EXTERNAL_CONTROLS.fullmatch(visible):
            continue
        emitted_body = True
        if start is None:
            start = first
        end = first + len(visible)
        if re.search(r"[。！？.!?][”’」』]?$", visible):
            yield text[start:end], speaker, marker
            start = None
    if start is not None:
        yield text[start:end], speaker, marker


def parse_external_profile(raw, filename, source_label, medium):
    """Keep individually reviewable quotes. A post supplies no verified evidence or social intent."""
    if filename:
        filename = PureWindowsPath(filename).name
        supported = (".png", ".jpg", ".jpeg", ".webp") if medium == "screenshot" else (".txt", ".md", ".markdown")
        if PureWindowsPath(filename).suffix.lower() not in supported:
            raise InputIssue("文件格式与所选的材料来源不一致。")
    report = {"id": uuid4().hex, "input_kind": "external_profile", "source_medium": medium,
              "filename": filename, "source_label": source_label or filename or "外部个人画像",
              "scope": "", "boundaries": "", "read_allowed": True, "method": "local", "created_at": now()}
    items = []
    for paragraph, speaker, marker in external_paragraphs(import_text(raw), medium):
        for part in re.split(r"(?<=[。！？!?])(?![”’」』])\s*|(?<=[。！？!?][”’」』])\s*|(?<=\.)\s+(?=[A-Z])", paragraph):
            quote = part.strip()
            if not re.search(r"[^\W\d_]", quote) or quote.rstrip("”’」』").endswith(("?", "？")):
                continue
            if len(quote) > 1600:
                raise InputIssue("单句过长，请先用换行分开再导入。")
            wording = re.sub(r"(?<=[\u3000-\u9fff])[ \t]*\r?\n[ \t]*(?=[\u3000-\u9fff])", "", quote)
            wording = re.sub(r"[ \t]*\r?\n[ \t]*", " ", wording)
            items.append(Item(text=wording, evidence=quote, external_quote=quote, source="external_profile",
                              external_speaker=speaker, external_marker=marker,
                              source_hint=SPEAKER_HINT[speaker], kind="inference", horizon="unspecified",
                              time_hint="未说明", report_id=report["id"]))
            if len(items) > 300:
                raise InputIssue("本次线索超过 300 条，请分批导入。")
    if not items:
        raise InputIssue("没有可核对的描述，请选取外部画像正文。")
    return report, items


def parse_report(raw, filename, source_label, use_model):
    text = import_text(raw)
    if use_model and not model.enabled():
        raise InputIssue("尚未配置模型。")
    if re.search(r"(?m)^#+\s*最终输出要求", text) and re.search(r"请.{0,20}(基于|按照|输出|生成)", text):
        raise InputIssue("这份材料包含报告生成说明，请粘贴 AI 生成的报告正文。")
    if filename:
        filename = PureWindowsPath(filename).name
        if PureWindowsPath(filename).suffix.lower() not in (".txt", ".md", ".markdown"):
            raise InputIssue("请选择 .md、.markdown 或 .txt 文件。")
    fields = sections(text)
    evidence_lines = []
    for line in fields.get("有依据的个人线索", "").splitlines():
        row = line.strip().strip("|｜")
        cells = re.split(r"[|｜]", row)
        if len(cells) > 1 and len(cells) != 4:
            raise InputIssue("个人线索的分隔行需要四列：内容、依据类型、来源线索、适用时间。也可以使用纯文本陈述。")
        if len(cells) == 1 and re.match(r"^(上述|以上|这些).*(不代表|不能直接视为|不构成)", row):
            continue
        evidence_lines.append(line)
    # Prefer the evidence section over a second retelling of the same facts.
    main = "\n".join(evidence_lines).strip() or fields.get("你目前对我的理解")
    if main:
        parsed = model.parse_import(main, "report", use_model)
        if "我期待的连接" in fields:
            for item in parsed:
                # Product behaviour in the evidence section describes the product's users.
                product_goal = re.search(
                    r"^在.{0,20}(产品设计|设计中)|^(想|希望)(开发|探索|设计).{0,40}(应用|产品|平台)",
                    item.evidence,
                )
                personal_request = re.search(r"给我推荐|向我推荐|我(本人|自己|个人)?(不想|不愿|不希望|希望|想)(认识|结识|被推荐)", item.evidence)
                if product_goal and not personal_request:
                    item.intent = "none"
    elif "我期待的连接" in fields:
        parsed = []
    else:
        parsed = model.parse_import(text, "report", use_model)
    if fields.get("我期待的连接"):
        parsed += explicit_intents(fields["我期待的连接"])
    if not parsed:
        raise InputIssue("报告中没有可核对的个人线索。")
    if len(parsed) > 300:
        raise InputIssue("本次线索超过 300 条，请分批导入。")
    report = {"id": uuid4().hex, "filename": filename, "source_label": source_label or filename or "粘贴的 AI 总结报告",
              "scope": fields.get("资料范围", ""), "boundaries": fields.get("信息使用边界", ""),
              "read_allowed": True, "method": "model" if use_model else "local", "created_at": now()}
    for i in parsed:
        i.report_id = report["id"]
    return report, parsed


def new_items(parsed, existing):
    def key(i):
        # A later statement can have the same wording with a different time or evidentiary basis.
        return (i.text.rstrip("。.!！").strip(), i.time_hint, i.kind, i.intent, bool(i.external_quote),
                i.external_speaker or "unknown", i.external_marker)
    seen = {key(i) for i in existing}
    changes = []
    for item in parsed:
        k = key(item)
        if k not in seen:
            changes.append(Change(category="import", item_id=item.id, after=item))
            seen.add(k)
    if not changes:
        raise InputIssue("这些内容已存在，没有新的线索。")
    return changes


def revise(changes, edits, report_id):
    current = {c.item_id: c for c in changes}
    for e in edits:
        if e.after is None:
            current.pop(e.item_id, None)
        else:
            e.after.report_id = report_id
            current[e.item_id] = e
    return list(current.values())

