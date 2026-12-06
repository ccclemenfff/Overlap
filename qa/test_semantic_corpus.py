from unittest import TestCase

from connection_discovery import discover
from connection_discovery.engine import facts_for
from .semantic_corpus import load_case


class SemanticCorpusTests(TestCase):
    def setUp(self):
        self.case = load_case()
        self.people = {v.user_id: v for v in self.case.contexts}

    def test_both_directions_have_competing_people_after_advice_and_permission_filters(self):
        for target, role in (("cheng-ye", "help_offer"), ("gu-qiao", "need")):
            with self.subTest(role=role):
                eligible = set()
                for person in self.people.values():
                    current = any(i.scene == "advice" and i.channel == "online" and i.read and i.match
                                  and i.confirmed and i.confirmed_on <= self.case.as_of
                                  and i.window.start <= self.case.as_of <= i.window.end for i in person.invitations)
                    if current and person.policy.enabled and any(
                            f.role == role for f in facts_for(person, self.case.as_of)):
                        eligible.add(person.user_id)
                self.assertIn(target, eligible)
                self.assertGreaterEqual(len(eligible - {target}), 3)

    def test_high_similarity_private_facts_are_ineligible_even_with_authorized_siblings(self):
        for uid, denied_id in (("su-he", "spare-copy"), ("luo-yi", "scan-question")):
            with self.subTest(uid=uid):
                person = self.people[uid]
                denied, = [f for f in person.facts if f.id == denied_id]
                self.assertTrue(denied.read and denied.confirmed)
                self.assertFalse(denied.match)
                eligible = facts_for(person, self.case.as_of)
                self.assertEqual(len(eligible), 1)
                self.assertNotIn(denied, eligible)

    def test_returning_target_to_v1_does_not_bypass_original_keys(self):
        gu, cheng = (self.people[uid] for uid in ("gu-qiao", "cheng-ye"))
        self.assertEqual([p.facts[0].key for p in (gu, cheng)], ["undo-image-repair", "scan-edit-history"])
        op, = discover({"as_of": self.case.as_of, "contexts": [gu, cheng]}).opportunities
        self.assertEqual((op.decision, op.reason_code), ("Skip", "no_basis"))
        self.assertFalse(any(op.preview_for.values()))
