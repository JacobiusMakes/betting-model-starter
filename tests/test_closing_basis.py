"""Compare the same price against one benchmark at a time."""
import math
import unittest
from itertools import product

from model import clv
from parlay_api import ParlayAPI


class ClosingBasisTests(unittest.TestCase):
    def test_removing_the_margin_can_reverse_the_result(self):
        fair, _ = ParlayAPI.devig(-105, -115, method="multiplicative")
        quoted = clv(100, -105)
        adjusted = clv(100, -105, closing_fair_prob=fair)
        self.assertAlmostEqual(quoted["prob_clv"] * 100, 1.22, places=2)
        self.assertAlmostEqual(quoted["decimal_clv_pct"], 2.44, places=2)
        self.assertAlmostEqual(adjusted["prob_clv"] * 100, -1.08, places=2)
        self.assertAlmostEqual(adjusted["decimal_clv_pct"], -2.17, places=2)

    def test_the_raw_example_and_keys_are_unchanged(self):
        raw = clv(120, 105)
        self.assertEqual(set(raw), {"prob_clv", "decimal_clv_pct"})
        self.assertAlmostEqual(raw["decimal_clv_pct"], (2.20 / 2.05 - 1) * 100)

    def test_fair_even_money_is_flat_at_either_sign(self):
        for price in (-100, 100):
            self.assertEqual(clv(price, -110, 0.50), {"prob_clv": 0, "decimal_clv_pct": 0})

    def test_price_and_probability_units_agree_on_both_sides(self):
        for entry, close, fair in product((-400, -105, 100, 145, 330), (-125, 150), (0.3, 0.5, 0.6, 0.8)):
            result = clv(entry, close, fair)
            implied = -entry / (100 - entry) if entry < 0 else 100 / (100 + entry)
            self.assertAlmostEqual(result["prob_clv"], fair - implied)
            self.assertAlmostEqual(result["decimal_clv_pct"], (fair / implied - 1) * 100)

    def test_probability_must_be_a_fraction(self):
        for p in (True, False, 49, -0.1, 0, 1, math.inf, math.nan, "0.49"):
            with self.subTest(p=p), self.assertRaises(ValueError):
                clv(120, 105, p)
