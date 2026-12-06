from copy import deepcopy
from datetime import date, timedelta
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import threading
import unittest
from unittest.mock import Mock

from pydantic import ValidationError

from connection_discovery.examples.judge.make_smoke import example
from connection_discovery.llm_judge import (Batch, MAX_CASES, MAX_RESPONSE_BYTES, MAX_TOKENS, Processor,
                                           ProviderError, judge)


def run(raw, send, **kw):
    processor = Processor(**example()["cases"][0]["a"]["grant"]["processor"])
    return judge(Batch.model_validate(raw), processor, send=send, **kw)


def scripted(messages, proposing=True):
    payload = json.loads(messages[-1]["content"])
    answer = {"decision": "propose" if proposing else "abstain", "reason": "依据双方本次明确表达。",
              "action": "在线上试读中标出误读的站名。" if proposing else None}
    for label in ("a", "b"):
        rows = {kind: row for row in payload[label] for kind in row["kinds"]}
        side = {"feasibility": "supported" if proposing else "unknown",
                "unknowns": [] if proposing else ["是否仍愿意安排具体行动需本人确认。"]}
        for key, kind in (("value", "fact"), ("intent", "intent"), ("timing", "timing"), ("burden", "burden")):
            side[key] = ({"ref": rows[kind]["ref"], "quote": rows[kind]["text"][:6],
                          "assessment": rows[kind]["text"]} if proposing else None)
        answer[label] = side
    return answer


class JudgeTests(unittest.TestCase):
    def test_valid_citations_and_data_minimization(self):
        batch = example()
        side = batch["cases"][0]["a"]
        extra = {**side["items"][0], "id": "other", "text": "未经本次模型处理授权的文本"}
        side["items"].append(extra)
        def respond(processor, messages):
            content = json.dumps(messages, ensure_ascii=False)
            for private in (extra["text"], side["owner"], side["items"][0]["source_ref"], "route-text"):
                self.assertNotIn(private, content)
            return json.dumps(scripted(messages))
        result = run(batch, respond)
        self.assertEqual(result["calls_attempted"], 1)
        item, = result["cases"]
        self.assertEqual(item["status"], "propose")
        self.assertEqual(item["citations"]["b4"]["owner"], "fictional-two")
        self.assertEqual(item["citations"]["a1"]["item_id"], "fact")

    def test_reject_wrong_owner_quote_source_kind_and_unknown_burden(self):
        for wrong in ("owner", "quote", "kind", "missing", "conflict", "invented", "extra"):
            with self.subTest(wrong=wrong):
                def respond(processor, messages):
                    out = scripted(messages)
                    side = out["a"]
                    if wrong == "owner": side["value"] = out["b"]["value"]
                    if wrong == "kind": side["timing"] = side["value"]
                    if wrong == "quote": side["burden"]["quote"] = "未表达过的引文"
                    if wrong == "missing": side["burden"] = None
                    if wrong == "conflict": side["feasibility"] = "conflict"
                    if wrong == "invented": side["intent"]["ref"] = "a100"
                    if wrong == "extra": out["publish"] = True
                    return json.dumps(out)
                result = run(example(), respond)["cases"][0]
                self.assertEqual(result, {"case_id": "folded-map", "status": "invalid_model_output"})

    def test_model_can_decline_and_no_config_does_not_simulate_an_answer(self):
        raw = example()
        send = Mock(side_effect=lambda proc, msg: json.dumps(scripted(msg, False)))
        out = run(raw, send)
        self.assertEqual(out["cases"][0]["status"], "abstain")
        send.assert_called_once()
        out = judge(Batch.model_validate(raw))
        self.assertEqual((out["calls_attempted"], out["cases"][0]["status"]), (0, "not_configured"))
        out = run(raw, send, dry_run=True)
        self.assertEqual((out["calls_attempted"], out["cases"][0]["status"]), (0, "ready"))
        send.assert_called_once()

    def test_veto_before_transport_and_missing_scope(self):
        for patch in ({"enabled": False}, {"blocked_users": ["fictional-one"]}, {"excluded_topics": ["route-text"]},
                      {"excluded_scenes": ["peer_exchange"]}, {"pause_all_until_resume": True}):
            raw = example()
            b = raw["cases"][0]["b"]
            b["grant"] = None
            b["policy"].update(patch)
            send = Mock()
            result = run(raw, send)
            self.assertIn(result["cases"][0]["status"], ["disabled_or_blocked", "excluded", "paused"])
            send.assert_not_called()
        yesterday = str(date.today() - timedelta(days=1))
        for change in ({"version": "v0"}, {"peer":"someone-else"}, {"run_id":"previous"}, {"owner":"other"},
                       {"active":False}, {"case_id":"other-case"}, {"valid":{"start":yesterday,"end":yesterday}},
                       {"processor":{"endpoint":"https://example.invalid/v1","model":"judge-smoke"}},
                       {"processor":{"endpoint":"http://127.0.0.1:8765/v1","model":"other"}}):
            raw = example()
            raw["cases"][0]["a"]["grant"].update(change)
            send = Mock()
            self.assertEqual(run(raw, send)["cases"][0]["status"], "no_current_model_grant")
            send.assert_not_called()

    def test_cannot_infer_consent_or_use_edited_or_stale_evidence(self):
        for patch in ({"text":"改后的段落"}, {"confirmed":False}, {"match":False}, {"read":False},
                      {"expires":str(date.today() - timedelta(days=1))}, {"topics":["unrelated"]}):
            raw = example()
            raw["cases"][0]["a"]["items"][1].update(patch)
            send = Mock()
            self.assertEqual(run(raw, send)["cases"][0]["status"], "insufficient_authorized_evidence")
            send.assert_not_called()

    def test_bounds_and_transport_errors(self):
        raw = example()
        base = raw["cases"][0]
        raw["cases"] = []
        for n in range(MAX_CASES):
            c = deepcopy(base)
            c["id"] = f"c{n}"
            for side in (c["a"], c["b"]): side["grant"]["case_id"] = c["id"]
            raw["cases"].append(c)
        send = Mock(side_effect=[ProviderError(), "not-json", "x" * (MAX_RESPONSE_BYTES + 1)])
        out = run(raw, send)
        self.assertEqual(out["calls_attempted"], MAX_CASES)
        self.assertEqual([c["status"] for c in out["cases"]], ["provider_error", "invalid_model_output", "invalid_model_output"])
        raw["cases"].append(deepcopy(base))
        with self.assertRaises(ValidationError): Batch.model_validate(raw)

    def test_prompt_budget_stops_before_transport(self):
        raw = example()
        for label in ("a", "b"):
            side = raw["cases"][0][label]
            for n in range(4):
                side["items"].append({**side["items"][0], "id": f"extra{n}"})
            for item in side["items"]:
                item["text"] = "虚" * 360
                side["grant"]["permitted"][item["id"]] = sha256(item["text"].encode()).hexdigest()
        send = Mock()
        result = run(raw, send)
        self.assertEqual((result["cases"][0]["status"], result["calls_attempted"]), ("input_budget", 0))
        send.assert_not_called()

    def test_peer_exclusion_takes_priority_over_pause(self):
        raw = example()
        raw["cases"][0]["a"]["policy"]["pause_new_until_resume"] = True
        raw["cases"][0]["b"]["policy"]["excluded_scenes"] = ["peer_exchange"]
        send = Mock()
        self.assertEqual(run(raw, send)["cases"][0]["status"], "excluded")
        send.assert_not_called()

    def test_http_wire_with_local_stub(self):
        requests = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                requests.append((self.path, self.headers.get("Authorization"), body))
                reply = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(scripted(body["messages"]))}}]}
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(reply).encode())
        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                batch = Batch.model_validate(example(port=server.server_port))
                out = judge(batch, batch.cases[0].a.grant.processor)
            finally:
                server.shutdown()
                worker.join(2)
        self.assertEqual(out["cases"][0]["status"], "propose")
        (path, auth, body), = requests
        self.assertEqual((path, auth, body["max_tokens"]), ("/v1/chat/completions", None, MAX_TOKENS))
        self.assertEqual(body["response_format"], {"type":"json_object"})
