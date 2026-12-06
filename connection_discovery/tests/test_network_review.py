from datetime import date, timedelta
import json
from unittest import TestCase

from pydantic import TypeAdapter

from connection_discovery import llm_judge as llm
from connection_discovery.examples.judge.network_fixture import fixture_grants, population
from connection_discovery.models import DiscoveryRequest
from connection_discovery.network_review import ReviewIndex


class Vector:
    def __matmul__(self, other):
        return 1.0


class NetworkReviewTests(TestCase):
    def setUp(self):
        self.request = population()
        self.index = ReviewIndex(self.request)
        self.processor = llm.Processor(endpoint="http://127.0.0.1:8765/v1", model="scripted-test")
        self.encoded = []

    def encode(self, text):
        self.encoded.append(text)
        return Vector()

    def run_index(self, **kwargs):
        return self.index.run("paper", "test", self.encode, **kwargs)

    def test_single_trigger_handles_different_vocabulary_and_veto(self):
        out = self.run_index()
        self.assertEqual({hit["peer"] for hit in out["candidates"]}, {"archive", "audio"})
        self.assertEqual(out["calls_attempted"], 0)
        self.assertEqual(out["metrics"]["rows_scanned"], 3)
        self.assertEqual(out["metrics"]["comparisons"], 2)
        self.assertEqual(len(self.encoded), 3)
        self.assertNotIn(self.request.contexts[-1].facts[0].detail, "".join(self.encoded))

    def test_permission_precedes_encoding_and_bounds_count_vetoed_rows(self):
        raw = self.request.model_dump()
        raw["contexts"][1]["facts"][0]["match"] = False
        raw["contexts"][2]["invitations"][0]["window"]["end"] = date.today() - timedelta(days=1)
        raw["contexts"][2]["invitations"][0]["window"]["start"] = date.today() - timedelta(days=2)
        self.index = ReviewIndex(DiscoveryRequest.model_validate(raw))
        out = self.run_index(scan=1)
        self.assertEqual((out["candidates"], out["metrics"]["rows_scanned"], self.encoded), ([], 1, []))
        self.index = ReviewIndex(self.request)
        out = self.run_index(scan=1, offset=2)
        self.assertEqual((out["metrics"]["rows_scanned"], out["metrics"]["scan_truncated"], out["candidates"]),
                         (1, True, []))

    def test_model_calls_only_for_bilaterally_approved_recalled_people(self):
        hits = self.run_index()["candidates"]
        grants = TypeAdapter(list[llm.ModelGrant]).validate_python(
            fixture_grants(self.request, hits, self.processor, "test"))
        sent = []

        def scripted(_, messages):
            sent.append(messages)
            side = {"value": None, "intent": None, "timing": None, "burden": None,
                    "feasibility": "unknown", "unknowns": ["未核实"]}
            return json.dumps({"decision": "abstain", "action": None, "reason": "未核实", "a": side, "b": side})

        out = self.run_index(processor=self.processor, send=scripted, grants=grants[:-1])
        self.assertEqual([case["status"] for case in out["cases"]], ["abstain", "no_current_model_grant"])
        self.assertEqual(out["calls_attempted"], len(sent))
        self.assertEqual(len(sent), 1)
        self.assertEqual(out["metrics"]["completion_token_ceiling"], llm.MAX_TOKENS)
        self.assertEqual(out["metrics"]["message_bytes_submitted"],
                         len(json.dumps(sent[0], ensure_ascii=False).encode()))
        payload = json.loads(sent[0][1]["content"])
        for side in ("a", "b"):
            self.assertEqual([set(row) for row in payload[side]], [{"ref", "text", "kinds"}] * 2)
        self.assertEqual(self.run_index(processor=self.processor, send=scripted, grants=grants,
                                       dry_run=True)["calls_attempted"], 0)
        self.assertEqual(len(sent), 1)

    def test_duplicate_grants_old_snapshots_and_bad_budgets(self):
        with self.assertRaises(ValueError):
            self.run_index(top=4)
        with self.assertRaises(ValueError):
            self.run_index(scan=129)
        hits = self.run_index()["candidates"]
        g = llm.ModelGrant.model_validate(fixture_grants(self.request, hits, self.processor, "test")[0])
        with self.assertRaises(ValueError):
            self.run_index(grants=[g, g])
        self.index = ReviewIndex(self.request.model_copy(update={"as_of": date.today() - timedelta(days=1)}))
        with self.assertRaises(ValueError):
            self.run_index()

    def test_unfaithful_action_keeps_both_owners_original_scopes_for_review(self):
        hit = next(row for row in self.run_index()["candidates"] if row["peer"] == "audio")
        grants = TypeAdapter(list[llm.ModelGrant]).validate_python(
            fixture_grants(self.request, [hit], self.processor, "test"))

        def wrong_action(_, messages):
            # Accurate substring citations cannot establish who promised to read whose map.
            payload = json.loads(messages[1]["content"])
            answer = {"decision": "propose", "action": "两人各自试读对方的折页并各回一条意见。",
                      "reason": "模型错误地把提供样稿也理解成帮人试读。"}
            for label in ("a", "b"):
                fact, invite = payload[label]
                side = {"feasibility": "supported", "unknowns": []}
                for field, row in (("value", fact), ("intent", invite), ("timing", invite), ("burden", invite)):
                    side[field] = {"assessment": "测试", "ref": row["ref"], "quote": row["text"][:5]}
                answer[label] = side
            return json.dumps(answer)

        out = self.run_index(processor=self.processor, grants=grants, send=wrong_action)
        proposed, = [c for c in out["cases"] if c["status"] == "propose"]
        self.assertEqual(proposed["review_state"], "needs_human_review")
        scope = proposed["participant_scope"]
        self.assertEqual(scope["a"]["owner"], "paper")
        self.assertEqual(scope["b"]["owner"], "audio")
        self.assertIn("让人试读这张折页", scope["a"]["intent_text"])
        self.assertIn("读一张已有路线图", scope["b"]["intent_text"])
