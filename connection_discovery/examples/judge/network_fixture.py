"""Author-created fictional network. Only this fixture may use the optional research adapter."""
import argparse
from datetime import date
from hashlib import sha256
import json
from pathlib import Path

from connection_discovery.models import DiscoveryRequest


def population():
    day = date.today().isoformat()
    data = [
        ("paper", "need", "reading-order", "正在试印一张公园散步折页，想知道读者在哪个拐角跟丢箭头。",
         "今天午休本来要在线校一张样，我愿意让人试读这张折页并标一次跟丢处，不用另开会。"),
        ("audio", "help_offer", "narrative-break", "我正在整理听众第一次找不到路线的时刻，想比较声音指引和纸面的误读。",
         "今天午休在线做指路测试，愿意顺手读一张已有路线图，把迷路的位置回给作者，不另约。"),
        ("archive", "help_offer", "map-catalog", "我把旧路线图按用途编目，正在核对散步地图的出版年份。",
         "今天午休在线，我只愿意回答出版年份的问题，这次不试读路线，也不看样稿。"),
        ("closed", "help_offer", "route-pilot", "正在找路径不清楚的拐角。",
         "今天在线愿意标记难以识别的箭头。"),
    ]
    people = []
    for owner, role, key, fact, invitation in data:
        common = dict(confirmed=True, read=True, match=True, confirmed_on=day)
        people.append(dict(user_id=owner, version="v1",
            policy=dict(source_ref="settings", enabled=True, blocked_users=["paper"] if owner == "closed" else [],
                        excluded_topics=[], excluded_scenes=[]),
            facts=[dict(**common, id="fact", source_ref="quote.1", role=role, key=key, detail=fact)],
            invitations=[dict(**common, id="invite", source_ref="quote.2", scene="advice", topics=[key],
                              channel="online", window={"start": day, "end": day}, detail=invitation)]))
    return DiscoveryRequest.model_validate({"as_of": day, "contexts": people})


def fixture_grants(request, candidates, processor, run_id):
    """Fixture-only authorship. Never issue grants for other populations."""
    if request != population():
        raise ValueError("Only today's exact authored example is eligible")
    people = {p.user_id: p for p in request.contexts}
    rows = []
    for candidate in candidates:
        for uid, peer in [("paper", candidate["peer"]), (candidate["peer"], "paper")]:
            person = people[uid]
            rows.append(dict(purpose="connection_judge", run_id=run_id, case_id=candidate["case_id"],
                owner=uid, peer=peer, version=person.version, processor=processor.model_dump(),
                valid=dict(start=request.as_of.isoformat(), end=request.as_of.isoformat()), active=True,
                permitted={e.id: sha256(e.detail.encode()).hexdigest() for e in [*person.facts, *person.invitations]}))
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--for-ranked", type=Path, help="issue synthetic grants for this worker output")
    parser.add_argument("--endpoint")
    parser.add_argument("--model")
    args = parser.parse_args()
    req = population()
    if args.for_ranked:
        from connection_discovery.llm_judge import Processor
        if not args.endpoint or not args.model:
            parser.error("provide the processor endpoint and model for this synthetic run")
        ranked = json.loads(args.for_ranked.read_text(encoding="utf-8-sig"))
        if ranked["trigger"] != "paper":
            parser.error("the fixture supports only the paper trigger")
        grants = fixture_grants(req, ranked["candidates"], Processor(endpoint=args.endpoint, model=args.model),
                                ranked["run_id"])
        args.output.write_text(json.dumps(grants, indent=2), encoding="utf-8")
    else:
        args.output.write_text(req.model_dump_json(indent=2), encoding="utf-8")
