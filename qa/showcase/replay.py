"""Offline fictional showcase. Run python -m qa.showcase.replay from the repository root."""
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import date, time, timedelta
from itertools import combinations
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from privacy_consent.api import create_app
from privacy_consent.connections import generate
from privacy_consent.store import Store


HERE = Path(__file__).parent
WELCOME = "我愿意自然碰见时点头，各练各的，随时可以跳过。"
SOLO = "我只想独练，不希望收到认识新人的推荐。"
BOUNDARY = "不约练，不等人。"
MEAL_WORDING = "练完之后，原本的晚饭路线也有机会擦肩。"
START, END = date(2026, 12, 7), date(2026, 12, 20)
AS_OF = START
DAYS = "一二三四五六日"


def control_report(person):
    return f"""## 资料范围
新编虚构对照，仅据本人本轮自述。仅限 2026-12-07 至 12-20。
## 你目前对我的理解
{person['statement']}
## 有依据的个人线索
- 我去的是{person['campus']}。｜本人明确表达｜对照自述·校区｜本轮
- 我去的是{person['venue']}。｜本人明确表达｜对照自述·场馆｜本轮
- 我原计划{person['weekly']} 在场。｜本人明确表达｜对照自述·原计划｜本轮
## 我期待的连接
**想认识或一起做什么**
{WELCOME if person['willing'] else '未说明。'}
**明确排除的匹配方向**
{BOUNDARY if person['willing'] else SOLO}
## 信息使用边界
默认未授权，逐项由本人复核。"""


def report_inputs():
    for key, alias in (("a", "阿沅"), ("b", "小禾")):
        yield alias, (HERE / "reports" / (key + ".md")).read_text(encoding="utf-8")
    for person in json.loads((HERE / "controls.json").read_text(encoding="utf-8")):
        yield person["alias"], control_report(person)


def request(client, method, route, **kwargs):
    return client.request(method, route, **kwargs).raise_for_status().json()


def set_match(client, item, version, allowed):
    return request(client, "PUT", "/api/personal-agent/items/" + item["id"] + "/review",
                   json={"version": version, "confirmed": True, "match_allowed": allowed})


def import_and_review(client, text):
    prefix = "/api/personal-agent"
    draft = request(client, "POST", prefix + "/reports/preview", json={
        "version": 0, "text": text, "read_allowed": True, "use_model": False})
    assert request(client, "GET", prefix + "/profile")["items"] == []
    profile = request(client, "POST", prefix + "/commit", json={
        "draft_id": draft["draft_id"], "selected": [c["item_id"] for c in draft["changes"]]})
    assert not any(i["match_allowed"] or i["confirmed"] for i in profile["items"])
    for item in profile["items"]:
        field = item["source_hint"].split("·")[-1]
        if field in {"校区", "场馆", "原计划", "照常练", "原晚饭去处", "原晚饭时段"} or item["text"] in {WELCOME, BOUNDARY, SOLO}:
            profile = set_match(client, item, profile["version"], True)
    return profile


@dataclass(frozen=True)
class Slot:
    weekday: int
    start: time
    end: time

    @classmethod
    def from_statement(cls, text):
        m = re.fullmatch(r"我原计划每周([一二三四五六日]) (\d\d:\d\d)–(\d\d:\d\d) 在(?:场|食堂)。", text)
        if m:
            start, end = time.fromisoformat(m[2]), time.fromisoformat(m[3])
            if start < end:
                return cls(DAYS.index(m[1]), start, end)
        return None


@dataclass(frozen=True)
class Choice:
    campus: str | None
    venue: str | None
    slot: Slot | None
    welcome: bool
    solo: bool
    interpretation_approved: bool
    meal_place: tuple[str, str] | None = None
    meal_slot: Slot | None = None


def current_choice(client):
    # Only the owner's private reader sees the profile. The group comparison
    # receives the scoped fields below, never a profile or a transcript.
    profile = request(client, "GET", "/api/personal-agent/profile")
    grants = request(client, "GET", "/me/grants")
    reads = {g["field"] for g in grants if g["source"] == "agent_report"
             and g["permission"] == "data_access" and g["status"] == "active"}
    items = [i for i in profile["items"] if i["confirmed"] and i["match_allowed"] and i["report_id"] in reads]
    labels = {i["source_hint"].split("·")[-1]: i["text"] for i in items}
    texts = {i["text"] for i in items}

    def location(field):
        m = re.fullmatch(r"我去的是(.+)。", labels.get(field, ""))
        return m[1] if m else None

    meal = re.fullmatch(r"我练完原计划去(.+校区)的(.+食堂)(?:堂食|打包)。", labels.get("原晚饭去处", ""))
    return Choice(location("校区"), location("场馆"), Slot.from_statement(labels.get("原计划", "")),
                  WELCOME in texts and BOUNDARY in texts, SOLO in texts,
                  any(i["kind"] == "inference" and i["source_hint"].endswith("·待本人核对的解释") for i in items),
                  meal.groups() if meal else None, Slot.from_statement(labels.get("原晚饭时段", "")))


def weekly_overlap(a, b, day):
    first = max(day, START)
    next_date = first + timedelta(days=(a.weekday - first.weekday()) % 7)
    start, end = max(a.start, b.start), min(a.end, b.end)
    if a.weekday == b.weekday and next_date <= END and start < end:
        return next_date.isoformat(), start.strftime("%H:%M"), end.strftime("%H:%M")
    return None


def dinner(left, right, day):
    if not left.meal_place or left.meal_place != right.meal_place or day > END:
        return "无可核对的共同晚饭去处", None
    both = left.meal_slot and right.meal_slot
    overlap = weekly_overlap(left.meal_slot, right.meal_slot, day) if both else None
    return ("同一食堂且原时段相交" if overlap else "仅同一生活圈，未证实会同时在"), overlap


def compare(left, right, day):
    if day > END:
        return "本轮已结束", None
    if left.solo or right.solo:
        return "本人要独练", None
    if not left.welcome or not right.welcome:
        return "缺本次互动意愿或边界", None
    if not all((left.slot, right.slot, left.campus, right.campus, left.venue, right.venue)):
        return "缺获准场所或时段", None
    if left.campus != right.campus:
        return "不同校区", None
    if left.venue != right.venue:
        return "同校不同馆", None
    overlap = weekly_overlap(left.slot, right.slot, day)
    if overlap is None:
        return "原时段不相交", None
    return "可提出点头邀请", overlap


def discover_group(choices, day):
    return {(a, b): compare(left, right, day)
            for (a, left), (b, right) in combinations(choices.items(), 2)}


def peer_previews(pair, approved):
    if any(not approved.get(uid) for uid in pair):
        return {}
    first, second = pair
    return {first: approved[second], second: approved[first]}


def meal_preview(pair, choices, meal_receipts):
    reason, overlap = dinner(choices[pair[0]], choices[pair[1]], AS_OF)
    wording = peer_previews(pair, meal_receipts) if overlap else {}
    return reason, overlap, wording


def run():
    with TemporaryDirectory() as tmp, ExitStack() as stack:
        store = Store(Path(tmp) / "demo.sqlite3")
        app = create_app(store)
        clients, aliases = {}, {}
        for alias, text in report_inputs():
            uid, token = store.create_user()
            client = stack.enter_context(TestClient(app, headers={"Authorization": "Bearer " + token}))
            import_and_review(client, text)
            clients[uid], aliases[uid] = client, alias
        choices = {uid: current_choice(c) for uid, c in clients.items()}
        assert not any(c.interpretation_approved for c in choices.values())
        before_guess = discover_group(choices, AS_OF)
        # Simulator drives the same participant review used for every other item.
        a = next(uid for uid in clients if aliases[uid] == "阿沅")
        profile = request(clients[a], "GET", "/api/personal-agent/profile")
        guess, = [i for i in profile["items"] if i["kind"] == "inference"]
        assert not guess["confirmed"] and not guess["match_allowed"]
        set_match(clients[a], guess, profile["version"], True)
        choices[a] = current_choice(clients[a])
        assert choices[a].interpretation_approved
        group = discover_group(choices, AS_OF)
        assert group == before_guess  # An accepted interpretation never supplies social intent.
        matches = [pair for pair, (_, overlap) in group.items() if overlap]
        assert len(group) == 15 and len(matches) == 1
        pair, = matches
        assert {aliases[u] for u in pair} == {"阿沅", "小禾"}
        official = generate(store)
        assert official == 0
        assert all(request(c, "GET", "/me/opportunities") == [] for c in clients.values())

        # Exact fictional disclosure receipts from the separate owner reviews.
        wording = {"阿沅": "碰巧照面时，有个人认得我就挺好。不用特地过来。",
                   "小禾": "我还是照自己的节奏练。遇上就打个招呼，谁先练完谁先走。"}
        approved = {uid: wording.get(alias) for uid, alias in aliases.items()}
        assert not peer_previews(pair, {**approved, a: None})
        meal_receipts = {uid: MEAL_WORDING for uid, alias in aliases.items() if alias in wording}
        meal_reason, meal_overlap, meal_lines = meal_preview(pair, choices, meal_receipts)
        assert not meal_preview(pair, choices, {**meal_receipts, a: None})[2]
        cards = {}
        for uid, text in peer_previews(pair, approved).items():
            owned = request(clients[uid], "GET", "/api/personal-agent/profile")["items"]
            routine = next((i["text"] for i in owned if i["source_hint"].endswith("·照常练")
                            and i["confirmed"] and i["match_allowed"]), None)
            reason = ("你核对过，你喜欢打个照面时被认出来，不用再安排下一件事。"
                      if choices[uid].interpretation_approved else routine)
            cards[aliases[uid]] = {"仅给本人的依据": reason, "对方允许你看到": text,
                                  "这次能做什么": "哪天自然碰见，点个头就好。也可以照旧练自己的。"}
            if uid in meal_lines:
                cards[aliases[uid]]["另一个生活交集"] = meal_lines[uid]
        # Withdrawing just the meal venue leaves the gym consent and schedule intact.
        meal_profile = request(clients[a], "GET", "/api/personal-agent/profile")
        place, = [i for i in meal_profile["items"] if i["source_hint"].endswith("·原晚饭去处")]
        set_match(clients[a], place, meal_profile["version"], False)
        choices[a] = current_choice(clients[a])
        after_meal_withdrawal = meal_preview(pair, choices, meal_receipts)
        assert after_meal_withdrawal[1:] == (None, {})
        assert discover_group(choices, AS_OF)[pair] == group[pair]
        # A separate counterfactual: keep the location, time and accepted interpretation.
        # The participant switches off matching on this round's welcome statement.
        initial_profile = request(clients[a], "GET", "/api/personal-agent/profile")
        welcome, = [i for i in initial_profile["items"] if i["text"] == WELCOME]
        paused_profile = set_match(clients[a], welcome, initial_profile["version"], False)
        choices[a] = current_choice(clients[a])
        assert choices[a].interpretation_approved and choices[a].slot
        paused = discover_group(choices, AS_OF)
        assert not any(overlap for _, overlap in paused.values())
        initial_profile = set_match(clients[a], welcome, paused_profile["version"], True)
        slot, = [i for i in initial_profile["items"] if i["source_hint"].endswith("·原计划")]
        set_match(clients[a], slot, initial_profile["version"], False)
        choices[a] = current_choice(clients[a])
        assert choices[a].interpretation_approved
        withdrawn = discover_group(choices, AS_OF)
        assert not any(overlap for _, overlap in withdrawn.values())
        assert all(request(c, "GET", "/me/opportunities") == [] for c in clients.values())
        return {"账户数": len(clients), "比较对数": len(group),
                "可邀请": [sorted(aliases[u] for u in p) for p in matches],
                "仅后台的首次交集": group[pair][1],
                "仅后台的晚饭交集": {"判断": meal_reason, "日期及时段": meal_overlap},
                "仅撤回食堂去处后": {"食堂": after_meal_withdrawal[0], "食堂卡片措辞": after_meal_withdrawal[2],
                            "健身房": group[pair][0]},
                "与阿沅的对照": {aliases[y if x == a else x]: reason for (x, y), (reason, _) in group.items()
                               if a in (x, y)},
                "双方的QA卡片预览": cards,
                "阿沅暂停本轮介绍后": paused[pair][0], "撤回阿沅时段后": withdrawn[pair][0], "正式卡": official}


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))
