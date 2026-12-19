import sqlite3
import unittest

from scout.demo import fixture, run
from scout.ranking import pick_shortlist
from scout.validator import validate_card


class DecisionTests(unittest.TestCase):
    def setUp(self):
        self.topics = {row["id"]: row for row in run()}

    def test_all_five_blocks_bypass_ranking(self):
        for key, gate, status in [
            ("debt_and_credit", "A", "Do Not Pursue"),
            ("sharing", "B", "Deprioritise"),
            ("lessons", "C", "Deprioritise"),
            ("music", "D", "Monitor"),
            ("delivery", "E", "Monitor"),
        ]:
            with self.subTest(key):
                row = self.topics[key]
                self.assertEqual(row["fired_gates"], [gate])
                self.assertEqual(row["status"], status)
                self.assertIsNone(row["ranking"])

    def test_publisher_boundary(self):
        before = self.topics["music"]
        after = next(r for r in run(True) if r["id"] == "music")
        self.assertEqual(len(before["derived"]["publishers"]), 4)
        self.assertEqual(len(after["derived"]["publishers"]), 5)
        self.assertEqual(after["status"], "Validate Next")
        self.assertTrue(after["validator"]["passed"])

    def test_shortlist_is_reproducible(self):
        self.assertEqual(list(self.topics.values()), run())
        self.assertEqual(self.topics["repairs"]["ranking"]["rank"], 1)
        self.assertTrue(self.topics["repairs"]["validator"]["passed"])

    def test_one_entry_per_topic_even_on_ties(self):
        first = self.topics["repairs"]
        other = {**first, "id": "second"}
        winners, reasons = pick_shortlist([other, first], lambda r: 50)
        self.assertEqual(winners, [first])
        self.assertIn("second", reasons)


class CitationTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        fixture(self.db)

    def valid(self, text, record="pop-repairs"):
        card = {"facts": [{"text": text, "ids": [record]}]}
        return validate_card(self.db, card, {"pop-repairs"})["passed"]

    def test_number_and_year_match(self):
        self.assertTrue(self.valid("The register listed 2300 providers in 2026."))

    def test_mismatched_count(self):
        self.assertFalse(self.valid("The register listed 8300 providers in 2026."))

    def test_wrong_or_missing_period(self):
        self.assertFalse(self.valid("The register listed 2300 providers in 2024."))
        self.assertFalse(self.valid("The register listed 2300 providers."))

    def test_wrong_topic_and_nonexistent_id(self):
        self.assertFalse(self.valid("The register listed 820 providers in 2026.", "pop-reuse"))
        self.assertFalse(self.valid("A register was published.", "missing"))
