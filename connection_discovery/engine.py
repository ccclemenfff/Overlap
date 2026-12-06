"""Deterministic, evidence-bound discovery on two or more authorized snapshots."""

from dataclasses import dataclass
from datetime import date, timedelta
from hashlib import sha256
from itertools import combinations, product
import json

from .models import (ConnectionOpportunity, ContextView, DiscoveryRequest, DiscoveryResult,
                     EvidenceRef, Fact, Policy, Source, Timing, Window)


@dataclass(frozen=True)
class Motif:
    scene: str
    left: tuple[Fact, ...] = ()
    right: tuple[Fact, ...] = ()

    @property
    def subjects(self):
        return {key for f in (*self.left, *self.right) if f.role != "known"
                for key in (f.key, f.method) if key}


def eligible(item: Source, today: date) -> bool:
    return bool(item.read and item.match and item.confirmed and item.confirmed_on <= today)


def facts_for(person: ContextView, today: date) -> list[Fact]:
    return sorted((f for f in person.facts if eligible(f, today)
                   and (f.expires is None or today <= f.expires)), key=lambda f: f.id)


def related(a: Fact, b: Fact) -> bool:
    if {a.role, b.role} in ({"need", "help_offer"}, {"need", "skill"}):
        need, offer = (a, b) if a.role == "need" else (b, a)
        if need.method:
            return need.method == offer.method
    return a.key == b.key


def joins(left, right, left_role, right_role):
    return [(a, b) for a in left if a.role == left_role
            for b in right if b.role == right_role and related(a, b)]


def bilateral_history(left, right, a_id, b_id):
    return [(a, b) for a in left if a.role == "known" and a.key == b_id
            for b in right if b.role == "known" and b.key == a_id]


def hypotheses(left, right, history):
    for forward, reverse in product(joins(left, right, "need", "skill"),
                                    joins(left, right, "skill", "need")):
        need, skill = forward
        offer, request = reverse
        if (need.method or need.key) != (offer.method or offer.key):
            yield Motif("collaboration", (need, offer), (request, skill))
    for scene, left_role, right_role in [
        ("advice", "need", "help_offer"), ("advice", "help_offer", "need"),
        ("exploration", "explore", "host"), ("exploration", "host", "explore"),
        ("discussion", "perspective", "perspective"), ("activity", "activity", "activity"),
        ("peer_exchange", "peer_goal", "peer_goal"),
    ]:
        for a, b in joins(left, right, left_role, right_role):
            yield Motif(scene, (a,), (b,))
    for (a, b), (trigger_a, trigger_b) in product(history, joins(left, right, "occasion", "occasion")):
        yield Motif("reconnection", (a, trigger_a), (b, trigger_b))


ACTIONS = {
    "collaboration": "交换两项技能，各完成对方目前缺少的一步",
    "advice": "围绕求助者的具体难点做一次经验答疑",
    "exploration": "由有经验且愿意带人的一方陪同完成首次尝试",
    "discussion": "围绕同一个具体问题交换各自的实践观察",
    "activity": "利用双方已有的活动计划结伴参加",
    "peer_exchange": "带上各自正在做的材料，就同一个任务相互反馈",
    "reconnection": "借双方正在关注的新契机，给旧识发起一次问候",
}


def rationale(scene, own, other):
    mine = "；".join(f.detail for f in own)
    theirs = "；".join(f.detail for f in other)
    if scene == "collaboration":
        return (f"你提出“{own[0].detail}”对方的经验是“{other[1].detail}”"
                f"你带来的“{own[1].detail}”也能回应对方的需求“{other[0].detail}”")
    if scene in ("advice", "exploration"):
        if own[0].role in ("need", "explore"):
            return f"你想推进的是“{mine}”有一位愿意提供具体支持的人：“{theirs}”"
        return f"你愿意提供“{mine}”对方眼下有一个可以用上这份经验的实际场景：“{theirs}”"
    if scene == "reconnection":
        return f"{own[0].detail} 你眼下的契机是“{own[1].detail}”对方也明确提到了“{other[1].detail}”"
    return f"你提到“{mine}”对方提到“{theirs}”两人可以{ACTIONS[scene]}。"


def ref(person, item):
    if isinstance(item, Policy):
        return EvidenceRef(user_id=person.user_id, version=person.version, id="policy",
                           source_ref=item.source_ref, role="policy")
    return EvidenceRef(user_id=person.user_id, version=person.version, id=item.id,
                       source_ref=item.source_ref, role=item.role if isinstance(item, Fact) else "invitation")


def matching_invitations(person, motif, side, today):
    subjects = {f.key for f in side if f.role != "known"}
    return sorted((i for i in person.invitations if eligible(i, today)
                   and i.scene == motif.scene and subjects.issubset(i.topics)), key=lambda i: i.id)


def decide_window(people, invitations, facts, today, familiar):
    """Select one realizable window, considering all invitation alternatives."""
    latest = min((f.expires for f in facts if f.expires), default=date.max)
    pauses = [p.policy.pause_all_through for p in people]
    if not familiar:
        pauses.extend(p.policy.pause_new_through for p in people)
    pause = max((d for d in pauses if d), default=date.min)
    options = []
    same_channel = False
    for a, b in product(*invitations):
        if a.channel != b.channel:
            continue
        same_channel = True
        end = min(a.window.end, b.window.end, latest)
        if pause >= end:
            continue
        start = max(a.window.start, b.window.start, pause + timedelta(days=1))
        if start <= end and today <= end:
            options.append((max(today, start), start, end, a.id, b.id, a, b))
    if not options:
        code = "no_live_window" if same_channel else "incompatible_channel"
        return "Skip", code, None, tuple(i[0] for i in invitations)
    first_day, start, end, _, _, a, b = min(options, key=lambda row: row[:5])
    if any(p.policy.pause_all_until_resume or (not familiar and p.policy.pause_new_until_resume)
           for p in people):
        return "Defer", "await_resume", None, (a, b)
    window = Window(start=start, end=end)
    if first_day > today:
        return "Defer", "future_window", window, (a, b)
    return "Recommend", "supported_now", window, (a, b)


MESSAGES = {
    "disabled": "当前授权关闭，停止配对。",
    "blocked_user": "双方之一已排除此人。",
    "excluded": "本机会命中了明确排除的方向或主题。",
    "interest_only": "仅有同好证据，缺少双方可一起做的具体事情。",
    "no_basis": "没有足够的有效双边证据支持具体机会。",
    "missing_intent": "缺少一方或双方针对这件事的已确认意愿。",
    "no_live_window": "在证据有效期内找不到双方都开放的当前或未来日期。",
    "incompatible_channel": "双方认可的交流渠道或公共活动场域没有交集。",
    "no_preview": "至少一方缺少可用于解释此次机会的授权摘要。",
    "future_window": "双方的意愿、暂停设置和证据有效期相交于未来日期。",
    "await_resume": "存在尚有效的共同窗口，但用户暂时暂停介绍；本人恢复后重新评估。",
    "supported_now": "评估日落在双方都开放且证据仍然有效的日期内。",
}


def evaluate(people, motif, today, history=(), initial_code=None):
    a, b = people
    users = (a.user_id, b.user_id)
    sides = (motif.left, motif.right)
    facts = (*motif.left, *motif.right)
    evidence = [ref(p, p.policy) for p in people]
    evidence.extend(ref(p, f) for p, side in zip(people, sides) for f in side)
    decision, code, window = "Skip", initial_code, None
    intents = [None, None]
    preview = {uid: [] for uid in users}
    approved = [[f.preview for f in side if f.preview and f.role != "known"] for side in sides]

    if code is None:
        if any(motif.scene in p.policy.excluded_scenes
               or motif.subjects.intersection(p.policy.excluded_topics) for p in people):
            code = "excluded"
        elif motif.scene in ("interest_only", "undetermined"):
            code = "interest_only" if facts else "no_basis"
        else:
            options = [matching_invitations(p, motif, side, today) for p, side in zip(people, sides)]
            intents = [group[0] if group else None for group in options]
            if not all(options):
                code = "missing_intent"
            else:
                familiar = bool(history)
                # A pause exemption itself needs current bilateral relationship evidence.
                timing_facts = facts
                if familiar and any(p.policy.pause_new_until_resume or
                                    (p.policy.pause_new_through and p.policy.pause_new_through >= today)
                                    for p in people):
                    timing_facts += history[0]
                    for p, f in zip(people, history[0]):
                        item = ref(p, f)
                        if item not in evidence:
                            evidence.append(item)
                decision, code, window, intents = decide_window(people, options, timing_facts, today, familiar)
                if decision == "Skip":
                    evidence.extend(ref(p, i) for p, group in zip(people, options) for i in group)
                if decision != "Skip" and not all(approved):
                    decision, code, window = "Skip", "no_preview", None
    for p, intent in zip(people, intents):
        if intent:
            item = ref(p, intent)
            if item not in evidence:
                evidence.append(item)

    if decision == "Recommend":
        preview = {a.user_id: approved[1], b.user_id: approved[0]}
    action = ACTIONS.get(motif.scene)
    reasons = {uid: MESSAGES[code] for uid in users}
    value = None
    if action:
        for i, uid in enumerate(users):
            reasons[uid] = rationale(motif.scene, sides[i], sides[1-i])
        value = f"{action}。可从“{motif.left[-1].detail}”和“{motif.right[-1].detail}”入手。"
    identity = [users, motif.scene, [[(f.role, f.key, f.method) for f in side] for side in sides]]
    digest = sha256(json.dumps(identity).encode()).hexdigest()[:24]
    withheld = [f"{p.user_id}/{f.id} 仅供内部核对，不提供对方预览。"
                for p, side in zip(people, sides) for f in side if not f.preview or f.role == "known"]
    uncertainty = [MESSAGES[code]] if decision != "Recommend" else ["双方对这次具体介绍的接受意愿仍需分别确认。"]
    if any(x.method and x.method == y.method and x.key != y.key for x in motif.left for y in motif.right):
        uncertainty.append("双方确认了同一种方法，该方法在另一个项目中的实际效果仍待尝试。")
    return ConnectionOpportunity(
        opportunity_id=digest, users=users, opportunity_type=motif.scene,
        intersection=[f.detail for f in facts], reasons=reasons, value=value,
        timing=Timing(evaluated_on=today, explanation=MESSAGES[code] if code in
                      ("supported_now", "future_window", "await_resume", "no_live_window", "incompatible_channel")
                      else "此决策未建立可发布的推荐时段。", window=window),
        intent_basis={uid: i.detail if i else None for uid, i in zip(users, intents)},
        preview_for=preview,
        cannot_disclose=["仅获匹配授权的内容", "未经逐条批准的措辞、内部理由和证据来源",
                         "身份、联系方式、精确位置、行动轨迹及原始会话", *withheld],
        decision=decision, reason_code=code,
        uncertainty=uncertainty,
        evidence=evidence,
    )


def pair(a, b, today):
    people = (a, b)
    if not a.policy.enabled or not b.policy.enabled:
        return [evaluate(people, Motif("undetermined"), today, initial_code="disabled")]
    if b.user_id in a.policy.blocked_users or a.user_id in b.policy.blocked_users:
        return [evaluate(people, Motif("undetermined"), today, initial_code="blocked_user")]
    left, right = facts_for(a, today), facts_for(b, today)
    history = bilateral_history(left, right, a.user_id, b.user_id)
    motifs = list(hypotheses(left, right, history))
    if not motifs:
        motifs = [Motif("interest_only", (x,), (y,)) for x, y in joins(left, right, "interest", "interest")]
    # Multiple anecdotes for the same concrete opportunity should produce one card.
    selected = {}
    order = {"Recommend": 0, "Defer": 1, "Skip": 2}
    for m in motifs or [Motif("undetermined")]:
        op = evaluate(people, m, today, history)
        priority = (order[op.decision], op.timing.window.start if op.timing.window else date.max)
        prior = selected.get(op.opportunity_id)
        if prior is None or priority < prior[0]:
            selected[op.opportunity_id] = (priority, op)
    return [op for _, op in selected.values()]


def discover(request: DiscoveryRequest | dict) -> DiscoveryResult:
    """No I/O, clock reads, persistence, or mutation of caller data."""
    request = DiscoveryRequest.model_validate(request)
    people = sorted(request.contexts, key=lambda p: p.user_id)
    results = [op for a, b in combinations(people, 2) for op in pair(a, b, request.as_of)]
    return DiscoveryResult(pair_count=len(people) * (len(people) - 1) // 2, opportunities=results)
