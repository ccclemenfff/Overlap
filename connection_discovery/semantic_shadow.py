"""Local embedding retrieval on a closed, fictional evaluation set. No publication."""
import argparse
from collections import Counter
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import shutil
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

from .engine import discover, eligible, facts_for
from .models import ContextView, DiscoveryRequest
from .shadow import ShadowIndex

MODEL = "Xenova/bge-small-zh-v1.5"
REVISION = "75c43b069aac4d136ba6bc1122f995fedcfd2781"
FILES = {"onnx/model_quantized.onnx": "15b717c382bcb518ba457b93ea6850ede7f4f1cd8937454aa06972366cd19bcc",
         "tokenizer.json": "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26"}
PREFIX = "为这个句子生成表示以用于检索相关文章："
DAY = date(2026, 12, 9)
TOP_K = 2
SCAN_LIMIT = 6
ROOT = Path(__file__).resolve().parent / "examples" / "semantic_recall"


def digest(path):
    with path.open("rb") as file:
        return sha256(file.read()).hexdigest()


def fetch(root):
    # This subcommand never opens the corpus; GET only the two pinned public files.
    for name, checksum in FILES.items():
        target = root / name
        if target.is_file() and digest(target) == checksum:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=target.parent, delete=False) as temp:
            staged = Path(temp.name)
        try:
            with urlopen(f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{name}", timeout=60) as response:
                with staged.open("wb") as output:
                    shutil.copyfileobj(response, output)
            if digest(staged) != checksum:
                raise ValueError(f"Checksum mismatch: {name}")
            staged.replace(target)
        finally:
            staged.unlink(missing_ok=True)


class Encoder:
    def __init__(self, root):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        for name, checksum in FILES.items():
            if not (root / name).is_file() or digest(root / name) != checksum:
                raise ValueError(f"Missing or incorrect local model file: {name}. Run fetch.")
        ort.disable_telemetry_events()
        config = ort.SessionOptions()
        config.intra_op_num_threads = 1
        self.session = ort.InferenceSession(str(root / "onnx/model_quantized.onnx"), config,
                                            providers=["CPUExecutionProvider"])
        self.tokenizer = Tokenizer.from_file(str(root / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=256)

    def __call__(self, text):
        import numpy as np

        tokens = self.tokenizer.encode(text)
        feeds = {"input_ids": [tokens.ids], "attention_mask": [tokens.attention_mask],
                 "token_type_ids": [tokens.type_ids]}
        hidden, = self.session.run(["last_hidden_state"], {k: np.asarray(v, dtype=np.int64) for k, v in feeds.items()})
        cls = hidden[0, 0]
        return cls / np.linalg.norm(cls)


def population(case="controls"):
    from .examples.report_corpus.replay import reviewed_view
    from personal_agent.context import Item

    # review.json is the corpus's affirmative second-session record. Start only
    # from its approved excerpts. No historical reports or private paths are opened.
    review = json.loads((ROOT.parent / "report_corpus/review.json").read_bytes())
    people = []
    for uid, record in review["people"].items():
        prior = [Item(text=record[key], evidence=record[key], source="report", kind="fact",
                      horizon="recent", intent=intent) for key, intent in [("fact", "none"), ("restriction", "exclude")]]
        people.append(reviewed_view(uid, prior, record, date.fromisoformat(review["as_of"]), aligned=False))
    if case == "qa":
        # Include the QA remote controls. The same eligibility function as for
        # every other entry removes them before any model call.
        data = json.loads((ROOT.parents[2] / "qa/fixtures/semantic-recall.json").read_bytes())
        cohort = json.loads((ROOT.parent / "cohort.json").read_bytes())
        people.extend(ContextView.model_validate(v) for v in cohort["contexts"] if v["user_id"] in ("lin", "rong"))
        for person in data["people"]:
            uid = person["owner"]
            common = dict(confirmed=True, confirmed_on=data["confirmed_on"])
            facts = [{**f, **common, "role": person["role"], "source_ref": f"qa.{uid}.{f['id']}"}
                     for f in person["facts"]]
            topics = [f["key"] for f in facts if f["read"] and f["match"]]
            people.append(ContextView.model_validate({
                "user_id": uid, "version": "v1", "policy": {"enabled": True, "source_ref": f"qa.{uid}.policy",
                    "excluded_scenes": [], "excluded_topics": [], "blocked_users": []}, "facts": facts,
                "invitations": [{**common, "id": "invite", "source_ref": f"qa.{uid}.invite", "read": True,
                    "match": True, "scene": "advice", "topics": topics, "channel": data["channel"],
                    "window": data["window"], "detail": person["invitation"]}]}))
        return DiscoveryRequest(as_of=data["as_of"], contexts=people)
    controls = DiscoveryRequest.model_validate_json((ROOT / "controls.json").read_bytes())
    if controls.as_of != DAY:
        raise ValueError("Evaluation dates disagree")
    return DiscoveryRequest(as_of=DAY, contexts=[*people, *controls.contexts])


@dataclass(frozen=True)
class Entry:
    owner: str
    role: str
    text: str
    topics: frozenset[str]


def entries_for(view: ContextView, day: date):
    if not view.policy.enabled or "advice" in view.policy.excluded_scenes:
        return []
    # All benchmark connections are new introductions.
    if view.policy.pause_all_until_resume or view.policy.pause_new_until_resume or any(
        end and end >= day for end in (view.policy.pause_all_through, view.policy.pause_new_through)
    ):
        return []
    entries = []
    for fact in facts_for(view, day):
        topics = frozenset(x for x in (fact.key, fact.method) if x)
        if fact.role not in ("need", "help_offer") or topics.intersection(view.policy.excluded_topics):
            continue
        for invitation in view.invitations:
            if (invitation.scene == "advice" and fact.key in invitation.topics
                    and invitation.channel == "online" and eligible(invitation, day)
                    and invitation.window.start <= day <= invitation.window.end):
                entries.append(Entry(view.user_id, fact.role, fact.detail + "\n" + invitation.detail, topics))
    if len(entries) > 1:
        raise ValueError("This benchmark expects one current evidence/invitation unit per owner")
    return entries


def rankings(request, encode, prefix=PREFIX):
    entries = [row for view in request.contexts for row in entries_for(view, request.as_of)]
    docs = {e.owner: encode(e.text) for e in entries}
    policies = {v.user_id: v.policy for v in request.contexts}
    ranked = {}
    for query in entries:
        vec = encode(prefix + query.text)
        scores = []
        policy = policies[query.owner]
        for peer in sorted(entries, key=lambda row: row.owner):
            other = policies[peer.owner]
            if peer.role == query.role or peer.owner == query.owner:
                continue
            if peer.owner in policy.blocked_users or query.owner in other.blocked_users:
                continue
            if peer.topics.intersection(policy.excluded_topics) or query.topics.intersection(other.excluded_topics):
                continue
            scores.append((peer.owner, float(vec @ docs[peer.owner])))
            if len(scores) >= SCAN_LIMIT:
                break
        scores.sort(key=lambda x: (-x[1], x[0]))
        ranked[query.owner] = [{"owner": uid, "cosine": round(score, 6)} for uid, score in scores]
    return ranked


def lexical_encoder(texts):
    """Character bigram TF-IDF, fitted only to the same eligible local documents."""
    import numpy as np

    def counts(text):
        runs = re.findall(r"[a-z0-9\u4e00-\u9fff]+", text.lower())
        return Counter(word[i:i + 2] for word in runs for i in range(len(word) - 1))

    frequencies = Counter()
    for text in texts:
        frequencies.update(counts(text).keys())
    vocab = sorted(frequencies)
    weights = np.array([1 + math.log((1 + len(texts)) / (1 + frequencies[t])) for t in vocab])

    def encode(text):
        tf = counts(text)
        vector = np.array([tf[t] for t in vocab]) * weights
        return vector / (np.linalg.norm(vector) or 1)

    return encode


def positions_for(ranked, gold):
    return {u: next((i for i, hit in enumerate(ranked[u], 1) if hit["owner"] == peer), None)
            for u, peer in gold.items()}


def experiment(root, case="controls"):
    from importlib.metadata import version

    req = population(case)
    idx = ShadowIndex(req)
    ranked = rankings(req, Encoder(root))
    keyed = {}
    for view in req.contexts:
        if view.user_id in ranked:
            pool = {hit["owner"] for hit in ranked[view.user_id]}
            keyed[view.user_id] = sorted(pool.intersection(idx.recall(view).candidates))
    texts = {e.owner: e.text for v in req.contexts for e in entries_for(v, req.as_of)}
    lexical = rankings(req, lexical_encoder(list(texts.values())), prefix="")
    # Freeze ranking before opening the answer key. It is used solely for metrics.
    expected = json.loads((ROOT / "expected.json").read_bytes()) if case == "controls" else [("gu-qiao", "cheng-ye")]
    # Score only directions with an eligible expected counterpart and actual
    # same-role competition under the identical text and access filters.
    gold = {u: v for a, b in expected for u, v in [(a, b), (b, a)]
            if len(ranked.get(u, ())) >= 2 and any(hit["owner"] == v for hit in ranked[u])}
    positions = positions_for(ranked, gold)
    top1 = sum(r == 1 for r in positions.values())
    top2 = sum(r is not None and r <= TOP_K for r in positions.values())
    n = len(gold)
    target = [v for v in req.contexts if v.user_id in ("cheng-ye", "gu-qiao")]
    op, = discover({"as_of": req.as_of, "contexts": target}).opportunities
    return {"case": case, "model": MODEL, "revision": REVISION,
            "runtime": {k: version(k) for k in ("onnxruntime", "numpy", "tokenizers")},
            "eligible_text_sha256": sha256(json.dumps(texts, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
            "day": req.as_of.isoformat(), "top_k": TOP_K, "scan_limit": SCAN_LIMIT,
            "eligible_people": len(ranked), "comparisons": sum(map(len, ranked.values())),
            "exact_key_candidates": keyed, "exact_key_hits": sum(peer in keyed[u] for u, peer in gold.items()),
            "top1_hits": top1, "top2_hits": top2, "queries": n,
            "mrr": round(sum(1/r for r in positions.values() if r) / n, 6) if n else None,
            "expected_ranks": positions, "rankings": ranked,
            "lexical_expected_ranks": positions_for(lexical, gold), "lexical_rankings": lexical,
            "unaligned_target_v1": {"decision": op.decision, "reason": op.reason_code}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("fetch", "run"))
    cache = Path(os.getenv("LOCALAPPDATA") or Path.home() / ".cache") / "Overlap-models/bge-small-zh-v1.5" / REVISION
    parser.add_argument("--model-dir", type=Path, default=cache)
    parser.add_argument("--case", choices=("controls", "qa"), default="controls")
    args = parser.parse_args()
    if args.action == "fetch":
        fetch(args.model_dir)
    else:
        print(json.dumps(experiment(args.model_dir, args.case), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
