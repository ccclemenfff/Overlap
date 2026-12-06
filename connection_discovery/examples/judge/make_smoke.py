"""Emit a new, entirely fictional, loopback-only smoke batch for today's date."""
from datetime import date
from hashlib import sha256
import json
import sys


def example(port=8765):
    today = date.today().isoformat()
    run, case_id = "synthetic-smoke", "folded-map"
    processor = {"endpoint": f"http://127.0.0.1:{port}/v1", "model": "judge-smoke"}
    data = {
        "fictional-one": [
            ("fact", "手里的折页样张摊开后，读者经常跳过换行后的站名。"),
            ("intent", "我愿意让人先读一段，再告诉我从哪个站名开始看乱。"),
            ("timing", "今天的线上校样时段可以留出十分钟。"),
            ("burden", "直接用已经发好的文字样张，不用任何人出门或另外备稿。"),
        ],
        "fictional-two": [
            ("fact", "我在做路线说明的读者测试，正想比较折页和单栏的误读位置。"),
            ("intent", "我愿意在自己的试读记录里加一段折页，把读错的站名回给编辑。"),
            ("timing", "我的线上试读也在今天，能留出十分钟。"),
            ("burden", "在已有试读里加一段就够，不用改期，也不承担后续校对。"),
        ],
    }
    sides = []
    for owner, rows in data.items():
        items = [{"id": kind, "source_ref": f"{owner}.{kind}", "confirmed": True, "confirmed_on": today,
                  "read": True, "match": True, "kinds": [kind], "topics": ["route-text"], "text": text}
                 for kind, text in rows]
        grant = {"purpose": "connection_judge", "run_id": run, "case_id": case_id, "owner": owner,
                 "peer": next(uid for uid in data if uid != owner), "version": "v1", "processor": processor,
                 "valid": {"start": today, "end": today}, "active": True,
                 "permitted": {i["id"]: sha256(i["text"].encode()).hexdigest() for i in items}}
        sides.append({"owner": owner, "version": "v1", "items": items, "grant": grant,
                      "policy": {"source_ref": "settings", "enabled": True, "excluded_scenes": [],
                                 "excluded_topics": [], "blocked_users": []}})
    return {"run_id": run, "as_of": today, "cases": [{"id": case_id, "scene": "peer_exchange",
            "topics": ["route-text"], "a": sides[0], "b": sides[1]}]}


if __name__ == "__main__":
    sys.stdout.buffer.write(json.dumps(example(), ensure_ascii=False, indent=2).encode() + b"\n")
