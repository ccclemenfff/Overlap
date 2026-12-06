"""Replay fictional reports only. Run as a module from the project root."""
import json
from collections import Counter
from datetime import date
from pathlib import Path

from connection_discovery import discover
from personal_agent.context import Item
from personal_agent.projection import build_snapshot
from personal_agent.reports import parse_report

ROOT = Path(__file__).resolve().parent


def read_reports():
    reports = {}
    for path in sorted((ROOT / "reports").glob("*.md")):
        _, reports[path.stem] = parse_report(path.read_text(encoding="utf-8"), path.name, None, False)
    return reports


def reviewed_view(owner, items, review, confirmed_on, aligned):
    """Apply only the explicit, fictional second-session confirmations."""
    topic = "retain-editable-scan" if aligned else review["key"]
    reviewed = []
    previews = {}
    for original in items:
        if original.text == review["fact"]:
            binding = {"role": review["role"], "key": topic}
            previews[original.id] = review["preview"]
        elif original.text == review["restriction"]:
            binding = {"excluded_topics": [review["excluded_topic"]]}
        else:
            reviewed.append(original)
            continue
        reviewed.append(original.model_copy(update={"confirmed": True, "match_allowed": True, "binding": binding}))
    if len(previews) != 1 or not any(r.binding and "excluded_topics" in r.binding for r in reviewed):
        raise ValueError(f"Review no longer identifies the original evidence for {owner}")
    reviewed.append(Item(text=review["followup"], evidence=review["followup"], source="supplement",
                         kind="fact", intent="seek", horizon="recent", confirmed=True, match_allowed=True,
                         binding={"scene": "advice", "topics": [topic], "channel": "online",
                                  "window": review["window"]}))
    snapshot = build_snapshot(owner, 2, reviewed, {r.id: confirmed_on for r in reviewed},
                              {r.id: 2 for r in reviewed})
    return snapshot.with_previews(previews)


def replay():
    reports = read_reports()
    review = json.loads((ROOT / "review.json").read_text(encoding="utf-8"))
    day = date.fromisoformat(review["as_of"])
    original = [build_snapshot(owner, 1, items, {}, {}).view for owner, items in reports.items()]
    initial = discover({"as_of": day, "contexts": original})
    results = {"reports": len(original), "pairs": initial.pair_count,
               "import_decisions": dict(Counter(o.decision for o in initial.opportunities))}
    for label, aligned, when in [("independent_keys", False, day), ("aligned_before_window", True, day),
                                ("aligned_in_window", True, date(2026, 12, 9))]:
        views = [reviewed_view(uid, reports[uid], data, day, aligned)
                 for uid, data in review["people"].items()]
        op, = discover({"as_of": when, "contexts": views}).opportunities
        results[label] = [op.decision, op.reason_code]
    return results


if __name__ == "__main__":
    print(json.dumps(replay(), ensure_ascii=False, indent=2))
