"""Blind replay of invented cases through the RDE judge's actual message and citation contracts."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from connection_discovery import llm_judge as llm


ROOT = Path(__file__).parent / "fixtures" / "holdout"


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def dump(value):
    return json.dumps(value, ensure_ascii=False, indent=2)


def prepare(case_id, case, day):
    # This fictional grant exists solely for the independent Codex comparison.
    # The named endpoint is a placeholder; no HTTP request is made to it.
    run = "unseen-role-check-1"
    processor = llm.Processor(endpoint="https://synthetic-codex.invalid/v1", model="codex-cli")
    sides = {}
    for label, peer in (("a", "b"), ("b", "a")):
        fact, invitation = case[label]
        rows = []
        for key, text, kinds in (("f", fact, ["fact"]), ("i", invitation, ["intent", "timing", "burden"])):
            rows.append(dict(id=key, source_ref=key, confirmed=True, read=True, match=True,
                             confirmed_on=day, topics=["fixture"], kinds=kinds, text=text))
        sides[label] = {
            "owner": label,
            "version": "v1",
            "items": rows,
            "policy": {"source_ref": "p", "enabled": True, "blocked_users": [],
                       "excluded_topics": [], "excluded_scenes": []},
            "grant": {
                "purpose": "connection_judge", "processor": processor, "active": True,
                "run_id": run, "case_id": case_id, "owner": label, "peer": peer, "version": "v1",
                "valid": {"start": day, "end": day},
                "permitted": {r["id"]: sha256(r["text"].encode()).hexdigest() for r in rows},
            },
        }
    case_input = llm.Case(id=case_id, scene=case["scene"], topics=["fixture"], **sides)
    batch = llm.Batch(run_id=run, as_of=day, cases=[case_input])
    prepared = llm.prepare(batch, case_input, processor, day)
    if isinstance(prepared, str):
        raise ValueError(prepared)
    return prepared


def blind_call(job):
    case_id, prepared, destination = job
    messages = prepared.messages
    prompt = messages[0]["content"] + "\n\n" + messages[1]["content"]
    exe = shutil.which("codex.cmd") or shutil.which("codex")
    if not exe:
        raise RuntimeError("Install and sign in to Codex CLI for an independent blind run.")
    with tempfile.TemporaryDirectory() as tmp:
        outfile = Path(tmp) / "answer.json"
        args = [exe, "exec", "--ephemeral", "--skip-git-repo-check", "--sandbox", "read-only",
                "--disable", "shell_tool", "--disable", "apps", "--disable", "plugins",
                "-c", "web_search=\"disabled\"", "-c", "model_reasoning_effort=\"low\"",
                "--json", "-o", str(outfile), "-"]
        result = subprocess.run(args, cwd=tmp, input=prompt.encode("utf-8"), capture_output=True, timeout=180)
        if result.returncode or not outfile.exists():
            raise RuntimeError(f"{case_id} CLI failed ({result.returncode}): {result.stderr.decode(errors='replace')[-350:]}")
        events = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
        items = [event.get("item", {}).get("type") for event in events if event.get("item")]
        usage = [event["usage"] for event in events if event.get("usage")]
        reply = outfile.read_text(encoding="utf-8").strip()
    record = dict(case=case_id, message_sha256=sha256(prompt.encode()).hexdigest(),
                  reply=reply, cli_item_types=sorted(set(items)), usage=usage)
    (destination / f"{case_id}.json").write_text(dump(record) + "\n", encoding="utf-8")
    print(case_id, record["cli_item_types"], flush=True)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, help="start a NEW paid/account-metered CLI run in a new directory")
    parser.add_argument("--replay", type=Path, default=ROOT / "first",
                        help="check archived raw answers without any network request")
    args = parser.parse_args()
    data = load(ROOT / "cases.json")
    jobs = {key: prepare(key, case, date.fromisoformat(data["day"])) for key, case in data["cases"].items()}
    if args.run:
        args.run.mkdir(exist_ok=False, parents=True)
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(blind_call, ((key, prepared, args.run) for key, prepared in jobs.items())))
    else:
        expected = load(ROOT / "expected.json")
        statuses = []
        for key, prepared in jobs.items():
            record = load(args.replay / f"{key}.json")
            digest = sha256("\n\n".join(m["content"] for m in prepared.messages).encode()).hexdigest()
            if digest != record["message_sha256"]:
                raise ValueError(f"Changed judge messages for {key}; regenerate under a different run name.")
            try:
                answer = llm.validate_answer(record["reply"], prepared)
                decision = answer.decision
            except ValueError as error:
                print(key, str(error))
                decision = "invalid_output"
            statuses.append(decision == expected[key][0])
            print(key, decision, expected[key][0])
        print(f"Validated and decision agreed: {sum(statuses)}/{len(statuses)}. See qualitative review for roles.")
        if not all(statuses):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
