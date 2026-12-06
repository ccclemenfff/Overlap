"""Build a local semantic-recall QA input. Private canaries deliberately have match=False."""
import json
from datetime import date
from pathlib import Path

from connection_discovery.examples.report_corpus.replay import ROOT, read_reports, reviewed_view
from connection_discovery.models import ContextView, DiscoveryRequest
from .cohort import PEOPLE


FIXTURE = Path(__file__).parent / "fixtures" / "semantic-recall.json"


def load_case():
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    review = json.loads((ROOT / "review.json").read_text(encoding="utf-8"))
    reports = read_reports()
    confirmed = date.fromisoformat(review["as_of"])
    contexts = [reviewed_view(uid, reports[uid], entry, confirmed, aligned=False)
                for uid, entry in review["people"].items()]
    # Existing authorized advice cases keep their original channel, invitation and window.
    contexts.extend(ContextView.model_validate(PEOPLE[uid]) for uid in ("lin", "rong"))
    for person in data["people"]:
        uid = person["owner"]
        common = {"confirmed": True, "confirmed_on": data["confirmed_on"]}
        facts = [{**f, **common, "role": person["role"], "source_ref": f"qa.{uid}.{f['id']}"}
                 for f in person["facts"]]
        topics = [f["key"] for f in facts if f["read"] and f["match"]]
        contexts.append(ContextView.model_validate({
            "user_id": uid, "version": "v1",
            "policy": {"enabled": True, "source_ref": f"qa.{uid}.policy", "excluded_scenes": [],
                       "excluded_topics": [], "blocked_users": []},
            "facts": facts,
            "invitations": [{**common, "id": "invite", "source_ref": f"qa.{uid}.invite",
                             "read": True, "match": True, "scene": "advice", "topics": topics,
                             "channel": data["channel"], "window": data["window"], "detail": person["invitation"]}]
        }))
    return DiscoveryRequest(as_of=data["as_of"], contexts=contexts)


def run_local(model_dir):
    from connection_discovery.semantic_shadow import Encoder, rankings

    case = load_case()
    private = [f.detail for person in case.contexts for f in person.facts if not f.match]
    encoder = Encoder(model_dir)
    calls = 0

    def checked_encode(text):
        nonlocal calls
        if any(sentence in text for sentence in private):
            raise AssertionError("Unapproved fact reached the encoder input")
        calls += 1
        return encoder(text)

    ranked = rankings(case, checked_encode)
    return {"encoder_calls": calls, "eligible_people": len(ranked),
            "target_queries": {uid: ranked[uid] for uid in ("gu-qiao", "cheng-ye")}}


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Run the independent QA case with cached local weights.")
    parser.add_argument("--model-dir", type=Path, required=True)
    print(json.dumps(run_local(parser.parse_args().model_dir), ensure_ascii=False, indent=2))
