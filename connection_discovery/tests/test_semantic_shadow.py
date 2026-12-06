from copy import deepcopy
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from connection_discovery import semantic_shadow as bench


class EqualVector:
    def __matmul__(self, other):
        return 1.0


class SemanticShadowTests(unittest.TestCase):
    def test_independent_qa_exact_inputs_and_forbidden_canaries(self):
        req = bench.population("qa")
        self.assertEqual(len(req.contexts), 10)
        actual = []
        def record(text):
            actual.append(text)
            return EqualVector()
        ranking = bench.rankings(req, record)
        self.assertEqual(set(ranking), {"gu-qiao", "cheng-ye", "su-he", "lu-fan", "yu-tong",
                                      "luo-yi", "an-ke", "xu-shan"})
        self.assertTrue(all(len(hits) == 4 for hits in ranking.values()))
        denied = []
        qa = json.loads((bench.ROOT.parents[2] / "qa/fixtures/semantic-recall.json").read_bytes())
        for person in qa["people"]:
            for f in person["facts"]:
                if not f["match"]:
                    denied.append(f["detail"])
                else:
                    text = f["detail"] + "\n" + person["invitation"]
                    self.assertIn(text, actual)
                    self.assertIn(bench.PREFIX + text, actual)
        self.assertEqual(len(denied), 2)
        self.assertTrue(all(d not in s for d in denied for s in actual))
        self.assertEqual(len(actual), 16)
        self.assertTrue(all(not f.preview for v in req.contexts if v.user_id in {p["owner"] for p in qa["people"]}
                            for f in v.facts))

    def test_fact_and_invitation_authority_checked_before_encoding(self):
        original = bench.population().contexts[0]
        for changes in [{"read": False}, {"match": False}, {"confirmed": False}]:
            for field in ("facts", "invitations"):
                view = deepcopy(original)
                records = getattr(view, field)
                records[0] = records[0].model_copy(update=changes)
                self.assertEqual(bench.entries_for(view, bench.DAY), [])
        view = original.model_copy(update={"policy": original.policy.model_copy(update={"pause_new_until_resume": True})})
        self.assertFalse(bench.entries_for(view, bench.DAY))
        view = original.model_copy(update={"policy": original.policy.model_copy(update={"blocked_users": ["gu-qiao"]})})
        case = bench.population()
        req = case.model_copy(update={"contexts": [view, *case.contexts[1:]]})
        ranks = bench.rankings(req, lambda _: EqualVector())
        self.assertNotIn("gu-qiao", [r["owner"] for r in ranks[view.user_id]])
        self.assertNotIn(view.user_id, [r["owner"] for r in ranks["gu-qiao"]])

    def test_input_contains_only_approved_fact_and_invitation(self):
        req = bench.population()
        view = req.contexts[0]
        row, = bench.entries_for(view, req.as_of)
        self.assertEqual(row.text, view.facts[0].detail + "\n" + view.invitations[0].detail)
        view.facts[0] = view.facts[0].model_copy(update={"preview": "PRIVATE_PREVIEW_MARKER", "key": "opaque"})
        invite = view.invitations[0].model_copy(update={"topics": ["opaque"]})
        view.invitations[0] = invite
        other, = bench.entries_for(view, req.as_of)
        self.assertEqual(row.text, other.text)

    @unittest.skipUnless(os.getenv("OVERLAP_TEST_EMBEDDING_DIR"), "optional pinned local ONNX model")
    def test_real_onnx_replay_without_network(self):
        with patch("socket.socket.connect", side_effect=AssertionError("offline replay made a network connection")):
            for case, name in [("controls", "results.json"), ("qa", "qa-results.json")]:
                actual = bench.experiment(Path(os.environ["OVERLAP_TEST_EMBEDDING_DIR"]), case)
                recorded = json.loads((bench.ROOT / name).read_bytes())
                self.assertEqual(actual["eligible_text_sha256"], recorded["eligible_text_sha256"])
                self.assertEqual(actual["expected_ranks"], recorded["expected_ranks"])
                self.assertEqual(actual["lexical_expected_ranks"], recorded["lexical_expected_ranks"])
                self.assertEqual(actual["exact_key_hits"], 0)
                self.assertEqual(actual["unaligned_target_v1"], {"decision":"Skip", "reason":"no_basis"})
                for uid, hits in recorded["rankings"].items():
                    for a, b in zip(actual["rankings"][uid], hits, strict=True):
                        self.assertEqual(a["owner"], b["owner"])
                        self.assertAlmostEqual(a["cosine"], b["cosine"], places=4)
