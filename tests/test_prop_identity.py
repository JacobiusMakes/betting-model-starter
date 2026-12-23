import contextlib
import io
from pathlib import Path
import unittest
from unittest.mock import patch

from model import fair_probs_from_book, prop_edges


class PropIdentityTests(unittest.TestCase):
    def setUp(self):
        self.ref = dict(
            bookmaker="reference", sport_key="basketball_nba", canonical_event_id="game-a",
            player="Alex Example", market_key="player_points", period="FULL", line=15.5,
            over_price=-110, under_price=-110,
        )
        self.offer = dict(self.ref, bookmaker="other", over_price=120, under_price=-140)

    def scan(self, *rows):
        return prop_edges(list(rows), baseline_book="reference", min_edge=0.01)

    def test_same_player_in_another_game(self):
        self.assertEqual(self.scan(self.ref, dict(self.offer, canonical_event_id="game-b")), [])

    def test_same_game_same_side(self):
        item, = self.scan(self.ref, self.offer)
        self.assertAlmostEqual(item.edge_pct, 0.5 - 100 / 220)
        self.assertEqual((item.side, item.price), ("over", 120))
        self.assertEqual((item.canonical_event_id, item.period, item.sport_key),
                         ("game-a", "FULL", "basketball_nba"))
        self.assertIn("game-a", str(item))

    def test_market_scope(self):
        for key, value in [("period", "1H"), ("sport_key", "basketball_wnba"),
                           ("line", 16.5), ("player", "Taylor"), ("market_key", "player_assists")]:
            with self.subTest(key=key):
                self.assertEqual(self.scan(self.ref, dict(self.offer, **{key: value})), [])

    def test_incomplete_selection_cannot_match_itself(self):
        for key in ("sport_key", "player", "period", "market_key", "line", "canonical_event_id"):
            a, b = self.ref.copy(), self.offer.copy()
            del a[key], b[key]
            with self.subTest(key=key):
                self.assertEqual(self.scan(a, b), [])
        for period in ("UNKNOWN", "unspecified", "  ", "ambiguous", None):
            self.assertEqual(self.scan(dict(self.ref, period=period),
                                       dict(self.offer, period=period)), [])

    def test_bad_reference_price(self):
        for price in (None, True, -85, 100.2, "invalid", float("inf"), float("nan")):
            with self.subTest(price=price):
                self.assertEqual(self.scan(dict(self.ref, under_price=price), self.offer), [])

    def test_valid_single_side_and_zero_threshold(self):
        item, = self.scan(dict(self.ref, line=0),
                          dict(self.offer, line="0", over_price="+120", under_price=None))
        self.assertEqual((item.line, item.price, item.side), (0, 120, "over"))
        self.assertEqual(self.scan(dict(self.ref, line=0), dict(self.offer, line=False)), [])

    def test_ambiguous_repeat_vs_duplicate(self):
        self.assertEqual(len(self.scan(self.ref, self.offer, self.offer)), 1)
        for row in [self.ref, self.offer]:
            collision = dict(row, over_price=150)
            self.assertEqual(self.scan(self.ref, self.offer, collision), [])
            self.assertEqual(self.scan(collision, self.offer, self.ref), [])

    def test_normalized_fantasy_and_missing_book(self):
        for flags in (dict(dfs_normalized=True), dict(is_dfs_flat_payout=True), dict(bookmaker="")):
            self.assertEqual(self.scan(self.ref, dict(self.offer, **flags)), [])
            self.assertEqual(self.scan(dict(self.ref, **flags), self.offer), [])

    def test_same_line_two_games_with_two_distinct_reference_prices(self):
        second = dict(self.ref, canonical_event_id="game-b", over_price=180, under_price=-205)
        rows = [self.ref, self.offer, second, dict(self.offer, canonical_event_id="game-b")]
        for order in (rows, rows[::-1]):
            compared = self.scan(*order)
            self.assertEqual([(x.canonical_event_id, x.side) for x in compared],
                             [("game-b", "under"), ("game-a", "over")])
            self.assertEqual(fair_probs_from_book(order, "reference"), {})
        self.assertEqual(list(fair_probs_from_book([self.ref], "reference")),
                         [("Alex Example", "player_points", 15.5)])

    def test_walkthrough_offline(self):
        text = (Path(__file__).resolve().parents[1] / "README.md").read_text()
        example = text.split("### Are you comparing the same game?")[1].split("```python")[1].split("```")[0]
        output = io.StringIO()
        with patch("requests.sessions.Session.request", side_effect=AssertionError), \
                contextlib.redirect_stdout(output):
            exec(example, {})
        empty, matched = output.getvalue().splitlines()
        self.assertEqual(empty, "[]")
        self.assertIn("game-a FULL", matched)
        self.assertIn("+4.55 pts", matched)
