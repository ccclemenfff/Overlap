"""Read-only, in-memory candidate recall experiment on a dated population snapshot."""
import argparse
from collections import Counter, defaultdict, deque
from dataclasses import asdict, dataclass
import json
from pathlib import Path

from .engine import discover, eligible, facts_for
from .models import ContextView, DiscoveryRequest, Fact


# One directional edge in the index. The reverse probes the complementary role.
ROLE_EDGES = {
    "need": [("collaboration", "skill"), ("advice", "help_offer")],
    "skill": [("collaboration", "need")],
    "help_offer": [("advice", "need")],
    "perspective": [("discussion", "perspective")],
    "activity": [("activity", "activity")],
    "peer_goal": [("peer_exchange", "peer_goal")],
    "explore": [("exploration", "host")],
    "host": [("exploration", "explore")],
    "known": [("reconnection", "known")],
}
Bucket = tuple[str, ...]


@dataclass(frozen=True)
class Posting:
    owner: str
    version: str
    fact_id: str
    topics: frozenset[str]


def signals(view: ContextView, fact: Fact):
    """Yield stored bucket, opposite-role probe and evidence, never a decision."""
    topics = frozenset(t for t in (fact.key, fact.method) if t and fact.role != "known")
    if topics.intersection(view.policy.excluded_topics):
        return
    post = Posting(view.user_id, view.version, fact.id, topics)
    for scene, opposite in ROLE_EDGES.get(fact.role, ()):
        if scene in view.policy.excluded_scenes:
            continue
        if fact.role == "known":
            if fact.key in view.policy.blocked_users or fact.key == view.user_id:
                continue
            # Both owners must name each other to produce the same bucket.
            keys = [("history", *sorted((view.user_id, fact.key)))]
        else:
            keys = [("topic", fact.key)]
            if scene in ("advice", "collaboration") and fact.method:
                if fact.role == "need":
                    keys.clear()  # A specified method constrains this need.
                keys.append(("method", fact.method))
        for key in keys:
            yield (scene, *key, fact.role), (scene, *key, opposite), post


@dataclass(frozen=True)
class Hit:
    scene: str
    route: str
    trigger_fact: str
    peer_fact: str
    peer_version: str


@dataclass
class Recall:
    owner: str
    version: str
    rows_scanned: int
    stop: str
    candidates: dict[str, list[Hit]]


class ShadowIndex:
    """A fixed as-of snapshot. A replacement trigger can also be a newly arrived user."""

    def __init__(self, request: DiscoveryRequest):
        self.as_of = request.as_of
        self.people = {}
        for view in request.contexts:
            facts = facts_for(view, self.as_of) if view.policy.enabled else []
            invitations = [i for i in view.invitations if eligible(i, self.as_of)] if view.policy.enabled else []
            self.people[view.user_id] = view.model_copy(update={"facts": facts, "invitations": invitations}, deep=True)
        self.buckets: dict[Bucket, list[Posting]] = defaultdict(list)
        for uid in sorted(self.people):
            for bucket, _, post in self._signals(self.people[uid]):
                self.buckets[bucket].append(post)
        self.posting_count = sum(len(rows) for rows in self.buckets.values())

    def _signals(self, view):
        if view.policy.enabled:
            for fact in facts_for(view, self.as_of):
                yield from signals(view, fact)

    def recall(self, changed: ContextView, *, rows=200, candidates=40, offset=0) -> Recall:
        """Count each row access, including self, duplicates and vetoed hits."""
        if min(rows, candidates, offset) < 0:
            raise ValueError("budgets and offset must be nonnegative")
        probes = defaultdict(list)
        for _, probe, source in self._signals(changed):
            if probe in self.buckets:
                probes[probe].append(source)
        # These are bucket headers and trigger-side references. No peer rows read yet.
        queue = deque((b, 0) for b in sorted(probes, key=lambda b: (len(self.buckets[b]), b)))
        found: dict[str, list[Hit]] = {}
        scanned = 0
        while queue and scanned < rows and len(found) < candidates:
            bucket, visited = queue.popleft()
            postings = self.buckets[bucket]
            post = postings[(offset + visited) % len(postings)]
            scanned += 1
            if visited + 1 < len(postings):
                queue.append((bucket, visited + 1))
            if post.owner == changed.user_id or post.owner in changed.policy.blocked_users:
                continue
            peer = self.people[post.owner]
            if changed.user_id in peer.policy.blocked_users or post.topics.intersection(changed.policy.excluded_topics):
                continue
            for source in probes[bucket]:
                if not source.topics.intersection(peer.policy.excluded_topics):
                    found.setdefault(post.owner, []).append(Hit(bucket[0], bucket[1], source.fact_id,
                                                               post.fact_id, post.version))
                    break  # One witness for this row suffices for subsequent full validation.
        stop = "exhausted"
        if queue:
            stop = "row_budget" if scanned >= rows else "candidate_budget"
        return Recall(changed.user_id, changed.version, scanned, stop, found)

    def evaluate(self, changed, recall):
        """Apply unchanged v1 rules to each unique candidate; no persistence or delivery."""
        if (changed.user_id, changed.version) != (recall.owner, recall.version):
            raise ValueError("trigger does not match recall")
        return [op for uid in recall.candidates
                for op in discover({"contexts": [changed, self.people[uid]],
                                    "as_of": self.as_of}).opportunities]


@dataclass(frozen=True, order=True)
class Outcome:
    users: tuple[str, str]
    scene: str
    opportunity_id: str
    decision: str
    reason_code: str
    start: str | None
    end: str | None


def outcome(op):
    window = op.timing.window
    return Outcome(op.users, op.opportunity_type, op.opportunity_id, op.decision, op.reason_code,
                   str(window.start) if window else None, str(window.end) if window else None)


def compare(request, index, budgets):
    baseline = {outcome(op) for op in discover(request).opportunities if op.decision != "Skip"}
    observed, evaluated_pairs = set(), set()
    per_trigger = []
    for uid in sorted(index.people):
        changed = index.people[uid]
        recall = index.recall(changed, **budgets)
        actionable = {outcome(op) for op in index.evaluate(changed, recall) if op.decision != "Skip"}
        observed.update(actionable)
        evaluated_pairs.update(tuple(sorted((uid, other))) for other in recall.candidates)
        per_trigger.append({"owner": uid, "rows_scanned": recall.rows_scanned, "stop": recall.stop,
                            "candidates": len(recall.candidates),
                            "missed_from_this_trigger": len({op for op in baseline if uid in op.users} - actionable)})
    return {"indexed_postings": index.posting_count, "buckets": len(index.buckets),
            "exhaustive_pairs": len(index.people) * (len(index.people) - 1) // 2,
            "shadow_unique_pairs": len(evaluated_pairs), "per_trigger": per_trigger,
            "rows_scanned": sum(t["rows_scanned"] for t in per_trigger),
            "pair_evaluations": sum(t["candidates"] for t in per_trigger),
            "baseline_decisions": dict(sorted(Counter(op.decision for op in baseline).items())),
            "shadow_decisions": dict(sorted(Counter(op.decision for op in observed).items())),
            "missed": [asdict(op) for op in sorted(baseline - observed)],
            "unexpected": [asdict(op) for op in sorted(observed - baseline)]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("population", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--changed", metavar="OWNER")
    mode.add_argument("--compare", action="store_true", help="Run all triggers and a separate exhaustive oracle")
    parser.add_argument("--replacement", type=Path, help="Post-change ContextView for the triggering owner")
    parser.add_argument("--rows", type=int, default=200)
    parser.add_argument("--candidates", type=int, default=40)
    parser.add_argument("--offset", type=int, default=0, help="Rotate the starting row of each bucket")
    args = parser.parse_args()
    if args.compare and args.replacement:
        parser.error("--replacement needs --changed")
    if min(args.rows, args.candidates, args.offset) < 0:
        parser.error("budgets and offset must be nonnegative")
    request = DiscoveryRequest.model_validate_json(args.population.read_bytes())
    index = ShadowIndex(request)
    budgets = dict(rows=args.rows, candidates=args.candidates, offset=args.offset)
    if args.compare:
        report = compare(request, index, budgets)
    else:
        view = (ContextView.model_validate_json(args.replacement.read_bytes()) if args.replacement
                else index.people.get(args.changed))
        if not view or view.user_id != args.changed:
            parser.error("supply the post-change snapshot for the triggering owner")
        recall = index.recall(view, **budgets)
        report = {**asdict(recall), "evaluated": [asdict(outcome(op)) for op in index.evaluate(view, recall)]}
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
