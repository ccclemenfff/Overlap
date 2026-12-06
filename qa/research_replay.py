"""Exercise the offline import functions against the research archive, emitting only counts."""
import argparse
from collections import Counter
from difflib import SequenceMatcher
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import statistics
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from personal_agent import screenshot_ocr
from personal_agent.context import InputIssue
from personal_agent.reports import parse_external_profile


ROOT = Path(__file__).resolve().parents[1] / "research" / "personal-context"
MIME = {".webp": "image/webp", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
# A lower-bound diagnostic for visible platform/UI tokens. Never print a match.
NOISE = re.compile(r"https?://|小红书号\s*[:：]|抖音号\s*[:：]|说点什么|复制链接|打开小红书|赞过这条|展开评论", re.I)


def assess(text, medium, totals):
    totals["inputs"] += 1
    try:
        _, items = parse_external_profile(text, None, None, medium)
    except InputIssue as exc:
        if "没有可核对" in str(exc):
            totals["no_candidates"] += 1
        else:
            totals["input_rejected"] += 1
        return
    totals["with_candidates"] += 1
    totals["candidates"] += len(items)
    totals["max_per_input"] = max(totals["max_per_input"], len(items))
    totals["over_50_candidates"] += int(len(items) > 50)
    for item in items:
        if item.confirmed or item.match_allowed or item.intent != "none" or item.kind == "fact":
            totals["unexpected_fact_or_permission"] += 1
        quote = item.external_quote or item.evidence
        if not quote or quote not in text:
            totals["missing_quote"] += 1
        if NOISE.search(item.text):
            totals["possible_ui_or_link"] += 1


def normalized(text):
    return "".join(c for c in text.casefold() if c.isalnum())


def run(base, all_images, text_only=False):
    core, passages, posts, images, inventory = (Counter() for _ in range(5))
    files = sorted((base / "cases").glob("*/image-*"))
    post_files = sorted((base / "cases").glob("*/post.txt"))
    core_path = base / "core-samples.jsonl"
    fingerprint = sha256()
    def read(path):
        data = path.read_bytes()
        fingerprint.update(path.relative_to(base).as_posix().encode() + b"\0" + sha256(data).digest())
        return data
    records = [json.loads(s) for s in read(core_path).decode("utf-8-sig").splitlines() if s.strip()]
    if not records or not files:
        raise ValueError("Expected the core JSONL and case images in the research directory")
    for row in records:
        if row["use"] != "offline_research_only":
            raise ValueError("Check the research-use designation before replaying this collection")
        assess(row["input"]["original_excerpt"], "text", core)
        for passage in row["input"]["original_passages"]:
            # The UI input has no editor annotations. Never feed it expected answers or author metadata.
            assess(passage["text"], "text", passages)
    for post in post_files:
        assess(read(post).decode("utf-8-sig"), "text", posts)
    text_results = {"core_excerpts": core, "core_passages": passages, "post_files": posts}
    if text_only:
        return {**text_results, "input_fingerprint": fingerprint.hexdigest()}
    app = FastAPI()
    app.include_router(screenshot_ocr.router)
    statuses = Counter()
    agreements = []
    seen = set()
    with TestClient(app) as client, patch("socket.socket.connect", side_effect=AssertionError("network disabled during OCR")):
        def upload(data, mime):
            return client.post("/reports/screenshot-text?read_allowed=true", content=data, headers={"Content-Type": mime})

        for file in files:
            mime = MIME[file.suffix.lower()]
            inventory[mime] += 1
            sample = (file.parent, mime)
            if not all_images and sample in seen:
                continue
            seen.add(sample)
            body = read(file)
            response = upload(body, mime)
            statuses[f"{mime} {response.status_code}"] += 1
            if response.status_code == 415 and mime == "image/webp":
                # Separate usability of the original file from recognition after manual format conversion.
                with Image.open(BytesIO(body)) as original:
                    converted = BytesIO()
                    original.save(converted, "PNG")
                response = upload(converted.getvalue(), "image/png")
                statuses[f"converted PNG {response.status_code}"] += 1
            if response.status_code == 503:
                raise RuntimeError("Install personal_agent/requirements-ocr.txt to run image recognition")
            if response.status_code != 200:
                continue
            ocr_text = response.json()["text"]
            assess(ocr_text, "screenshot", images)
            reference = file.parent / "ocr" / (file.stem + ".txt")
            if reference.exists():
                a, b = normalized(ocr_text), normalized(read(reference).decode("utf-8-sig"))
                if a and b:
                    agreements.append(SequenceMatcher(None, a, b, autojunk=False).ratio())
    return {
        **text_results, "input_fingerprint": fingerprint.hexdigest(),
        "native_image_inventory": inventory, "sampled_case_count": len({case for case, _ in seen}),
        "uploads_by_format_status": statuses, "recognized_images": images,
        "reference_pairs": len(agreements),
        "exact_reference_agreement": agreements.count(1.0),
        "min_reference_agreement": round(min(agreements), 3) if agreements else None,
        "median_reference_agreement": round(statistics.median(agreements), 3) if agreements else None,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--all-images", action="store_true", help="Default: first native image per case and format")
    mode.add_argument("--text-only", action="store_true", help="Skip image recognition")
    args = parser.parse_args()
    print(json.dumps(run(args.root, args.all_images, args.text_only), ensure_ascii=False, indent=2))
