"""Build reviewable edits. A clarification never mutates the current context."""
from __future__ import annotations

import re

from .context import Change, InputIssue, Item, horizon, item_from, social_intent, validate_text


class Clarify(InputIssue):
    pass


def referenced_item(comment: str, items: list[Item], target: Item | None) -> Item:
    if target:
        return target
    matches = [it for it in items if it.text.rstrip("。") in comment]
    if len(matches) == 1:
        return matches[0]
    raise Clarify("你指的是描述中的哪一句？请点选那一句，再提交这条意见。")


def propose_feedback(comment: str, items: list[Item], target: Item | None) -> list[Change]:
    comment = validate_text(comment, 8000)
    source = "sentence_comment" if target else "overall_comment"
    if re.search(r"不要删除|别删|不用删除|不想删除|不确定|也许|是否|[?？]", comment):
        raise Clarify("你希望现在具体改动哪一处？可以写出希望保留或替换的说法。")

    if re.search(r"^(请|我想|我希望|麻烦)?(删除|删掉|忘记|移除|清除)|不要(再)?(保存|保留|存储)", comment):
        old = referenced_item(comment, items, target)
        if re.search(r"但|另外|同时|除外|除了|保留.+部分", comment):
            raise Clarify("请指出要完整删除的那一条信息。")
        return [Change(category="data_deletion", item_id=old.id, after=None)]

    if re.search(r"(不(要|想|允许|希望|能)|禁止|不能|别).*(用|拿|用于|使用|参与).*(匹配|发现连接|推荐)|不参与匹配|不用于匹配", comment):
        old = referenced_item(comment, items, target)
        return [Change(category="matching_scope", item_id=old.id,
                       after=old.model_copy(update={"match_allowed": False}))]

    if target is None and items and re.search(r"我(其实)?不是|不是.+而是|更正为|应改为", comment):
        target = referenced_item(comment, items, None)
    clauses = re.split(r"[。；;！\n]+|[，,]?\s*(?:但是|但(?!(?:是)?愿)|不过)\s*|[，,]\s*(?=(?:我)?(?:最近|暂时|不想|不希望|不代表|也想|希望|想尝试))", comment)
    changes: list[Change] = []
    used_target = False
    for clause in filter(None, (c.strip(" ，,") for c in clauses)):
        intent = social_intent(clause)
        if intent != "none":
            category = {"explore": "future_exploration", "only": "matching_scope"}.get(intent, "preference_adjustment")
            # A targeted change to an existing social direction supersedes that direction.
            replace = target if target and target.intent != "none" and not used_target else None
            if re.search(r"也想|还想|另外|同时", clause) or (
                    replace and replace.horizon == "long_term" and horizon(clause) == "recent"):
                replace = None
        elif re.search(r"(更喜欢|倾向于|偏好|不喜欢)", clause):
            category = "preference_adjustment"
            replace = target if target and not used_target and target.kind == "tendency" else None
        elif re.search(r"(?:我|本人)(?:其实|确实|已经|一直|长期|最近|目前|现在|曾经|曾|在|不是|是|做|擅长|喜欢|有|会)|^改为|^应改为|^更正为", clause):
            category = "fact_correction"
            correction = len([c for c in clauses if c.strip()]) == 1 or re.search(r"其实|不是|更正|改为", clause)
            if target and target.kind == "inference" and "确实" in clause:
                correction = True
            replace = target if correction and target and not used_target and target.intent == "none" else None
        else:
            raise Clarify("这句话希望怎样改变描述或今后的连接？请补充一个具体说法。")
        clause = re.sub(r"^(?:改为|应改为|更正为)[：:\s]*", "", clause)
        new = item_from(clause, source)
        new.confirmed = True  # only applied after explicit review
        if replace:
            new.id = replace.id
            used_target = True
        changes.append(Change(category=category, item_id=new.id, after=new))
    if not changes:
        raise Clarify("你希望更新哪一处？")
    return changes

