"""Run one private, bounded semantic retrieval and evidence review on a current snapshot."""
import argparse
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
import json
from math import isfinite
import os
from pathlib import Path

from pydantic import TypeAdapter

from . import llm_judge as llm
from .engine import eligible, facts_for
from .models import ContextView, DiscoveryRequest, Fact, Invitation, Key
from .semantic_shadow import Encoder, PREFIX, REVISION


# Scenes that can be represented by one fact and one invitation per person.
PARTNER = {"advice": {"need": "help_offer", "help_offer": "need"},
           "discussion": {"perspective": "perspective"}, "activity": {"activity": "activity"},
           "exploration": {"explore": "host", "host": "explore"},
           "peer_exchange": {"peer_goal": "peer_goal"}}


@dataclass(frozen=True)
class Unit:
    owner: ContextView
    fact: Fact
    invitation: Invitation
    topics: frozenset

    @property
    def text(self):
        return self.fact.detail + "\n" + self.invitation.detail


def units(view, day):
    p = view.policy
    if (not p.enabled or p.pause_all_until_resume or p.pause_new_until_resume
            or any(end and end >= day for end in (p.pause_all_through, p.pause_new_through))):
        return
    by_topic = defaultdict(list)
    for invite in view.invitations:
        if (eligible(invite, day) and invite.scene in PARTNER and invite.scene not in p.excluded_scenes
                and invite.window.start <= day <= invite.window.end and len(invite.detail) <= 360):
            for topic in set(invite.topics):
                by_topic[topic].append(invite)
    for fact in facts_for(view, day):
        for invite in by_topic[fact.key]:
            topics = frozenset([*invite.topics, fact.key, *([fact.method] if fact.method else [])])
            if (fact.role in PARTNER[invite.scene] and len(fact.detail) <= 360
                    and len(topics) <= 6 and not topics.intersection(p.excluded_topics)):
                yield Unit(view, fact, invite, topics)


def make_side(unit, grant):
    items = []
    for src, kinds, expires in [(unit.fact, ["fact"], unit.fact.expires),
                                (unit.invitation, ["intent", "timing", "burden"], unit.invitation.window.end)]:
        items.append(llm.Evidence(**src.model_dump(include=set(llm.Source.model_fields)), kinds=kinds,
                                  text=src.detail, topics=sorted(unit.topics), expires=expires))
    return llm.Side(owner=unit.owner.user_id, version=unit.owner.version, policy=unit.owner.policy,
                    items=items, grant=grant)


def case_key(left, right):
    key = [(u.owner.user_id, u.owner.version, u.fact.id, u.invitation.id) for u in (left, right)]
    return "pair-" + sha256(json.dumps(key, separators=(",", ":")).encode()).hexdigest()[:32]


class ReviewIndex:
    """Build inexpensive postings once; compute vectors only for eligible rows seen by this trigger."""

    def __init__(self, request: DiscoveryRequest):
        self.day = request.as_of
        self.users = {}
        self.buckets = defaultdict(list)
        for view in sorted(request.contexts, key=lambda v: v.user_id):
            rows = list(units(view, self.day))
            self.users[view.user_id] = rows
            for row in rows:
                self.buckets[(row.invitation.scene, row.invitation.channel, row.fact.role)].append(row)

    def run(self, trigger, run_id, encode, *, grants=(), processor=None, send=llm.chat_completion,
            scan=24, top=2, offset=0, dry_run=False):
        TypeAdapter(Key).validate_python(run_id)
        if self.day != date.today():
            raise ValueError("supply a current snapshot for review")
        if trigger not in self.users or not (1 <= top <= llm.MAX_CASES and 1 <= scan <= 128 and offset >= 0):
            raise ValueError("unknown trigger or invalid limits")
        allowed = {}
        for grant in grants:
            key = (grant.case_id, grant.owner)
            if key in allowed:
                raise ValueError("duplicate model grant for one case and participant")
            allowed[key] = grant
        queue = deque()
        for left in self.users[trigger]:
            role = PARTNER[left.invitation.scene][left.fact.role]
            bucket = self.buckets.get((left.invitation.scene, left.invitation.channel, role))
            if bucket:
                queue.append((left, bucket, 0))
        scores = {}
        vectors = {}
        seen = comparisons = 0
        while queue and seen < scan:
            left, bucket, i = queue.popleft()
            right = bucket[(offset + i) % len(bucket)]
            seen += 1
            if i + 1 < len(bucket):
                queue.append((left, bucket, i + 1))
            peer = right.owner.user_id
            if (peer == trigger or peer in left.owner.policy.blocked_users or trigger in right.owner.policy.blocked_users
                    or left.topics.intersection(right.owner.policy.excluded_topics)
                    or right.topics.intersection(left.owner.policy.excluded_topics) or len(left.topics | right.topics) > 10):
                continue
            query, doc = PREFIX + left.text, right.text
            for text in (query, doc):
                if text not in vectors:
                    vectors[text] = encode(text)
            score = float(vectors[query] @ vectors[doc])
            comparisons += 1
            if isfinite(score) and (peer not in scores or score > scores[peer][0]):
                scores[peer] = (score, left, right)
        candidates, cases = [], []
        for peer in sorted(scores, key=lambda uid: (-scores[uid][0], uid))[:top]:
            score, left, right = scores[peer]
            cid = case_key(left, right)
            candidates.append({"case_id": cid, "peer": peer, "similarity": round(score, 5),
                               "evidence_ids": [[u.fact.id, u.invitation.id] for u in (left, right)]})
            cases.append(llm.Case(id=cid, scene=left.invitation.scene, topics=sorted(left.topics | right.topics),
                                  a=make_side(left, allowed.get((cid, trigger))),
                                  b=make_side(right, allowed.get((cid, peer)))))
        byte_count = 0

        def counted(processor, messages):
            nonlocal byte_count
            byte_count += len(json.dumps(messages, ensure_ascii=False).encode())
            return send(processor, messages)

        out = llm.judge(llm.Batch(run_id=run_id, as_of=self.day, cases=cases), processor, send=counted,
                        dry_run=dry_run) if cases else {"run_id": run_id, "calls_attempted": 0, "cases": []}
        for case, result in zip(cases, out["cases"]):
            if result["status"] == "propose":
                # An exact substring can omit a condition or misassign the verb. Let
                # a reviewer compare each person's full approved intent with the draft action.
                result["review_state"] = "needs_human_review"
                scope = {}
                for label, side in (("a", case.a), ("b", case.b)):
                    ref = result["judgment"][label]["intent"]["ref"]
                    item_id = result["citations"][ref]["item_id"]
                    invitation = next(item for item in side.items if item.id == item_id)
                    scope[label] = {"owner": side.owner, "item_id": item_id, "intent_text": invitation.text}
                result["participant_scope"] = scope
        return {**out, "as_of": self.day.isoformat(), "trigger": trigger, "candidates": candidates, "metrics": {
            "snapshot_accounts": len(self.users), "rows_scanned": seen, "scan_truncated": bool(queue),
            "embeddings": len(vectors), "comparisons": comparisons, "unique_peers_scored": len(scores),
            "message_bytes_submitted": byte_count, "completion_token_ceiling": out["calls_attempted"] * llm.MAX_TOKENS}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--trigger", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--grants", type=Path)
    cache = Path(os.getenv("LOCALAPPDATA") or Path.home() / ".cache") / "Overlap-models/bge-small-zh-v1.5" / REVISION
    parser.add_argument("--model-dir", type=Path, default=cache)
    parser.add_argument("--endpoint")
    parser.add_argument("--model")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--scan", type=int, default=24)
    parser.add_argument("--top", type=int, default=2)
    parser.add_argument("--offset", type=int, default=0)
    args = parser.parse_args()
    if bool(args.endpoint) != bool(args.model):
        parser.error("specify --endpoint and --model together")
    try:
        request = DiscoveryRequest.model_validate_json(args.snapshot.read_bytes())
        grants = TypeAdapter(list[llm.ModelGrant]).validate_json(args.grants.read_bytes()) if args.grants else []
        processor = llm.Processor(endpoint=args.endpoint, model=args.model) if args.model else None
        out = ReviewIndex(request).run(args.trigger, args.run_id, Encoder(args.model_dir), grants=grants,
                processor=processor, scan=args.scan, top=args.top, offset=args.offset, dry_run=args.dry_run)
    except (ValueError, OSError, ImportError):
        parser.exit(2, "Invalid input, missing local encoder, or unavailable files. See NETWORK_REVIEW.md.\n")
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
