"""Exercise the library and the actual first notebook cells on the same boards."""
import contextlib
import io
import json
import unittest
from pathlib import Path

import pandas as pd

from model import h2h_edges


def book(key, home, away):
    return dict(key=key, markets=[dict(key="h2h", outcomes=[
        dict(name="Home", price=home), dict(name="Away", price=away)])])


def game(*books, key="game1"):
    return dict(id=key, sport_key="basketball_nba", home_team="Home",
                away_team="Away", bookmakers=list(books))


def notebook(events):
    cells = json.loads((Path(__file__).parents[1] / "01-fetch-odds.ipynb").read_text())["cells"]
    scope = dict(events=events, SPORT="basketball_nba", pd=pd)
    with contextlib.redirect_stdout(io.StringIO()):
        for cell in cells:
            if cell["id"] in {"e49d219a", "9f6c0390", "fdb0bdf6", "35511ed0"}:
                exec("".join(cell["source"]), scope)
    return scope


class MoneylineTests(unittest.TestCase):
    def setUp(self):
        self.ref = book("draftkings", -110, -110)
        self.other = book("fanduel", 120, -135)

    def skip(self, events):
        with self.subTest(reader="Python"):
            self.assertEqual(h2h_edges(events, min_edge=-1), [])
        with self.subTest(reader="notebook"):
            self.assertTrue(notebook(events)["comparison"].empty)

    def test_separate_pulls_never_create_a_comparison(self):
        self.skip([game(self.ref), game(self.other)])

    def test_draw_with_or_without_price_is_still_a_third_outcome(self):
        for side in (self.ref, self.other):
            for price in (None, 300):
                side["markets"][0]["outcomes"].append(dict(name="Draw", price=price))
                self.skip([game(self.ref, self.other)])
                side["markets"][0]["outcomes"].pop()

    def test_two_singletons_cannot_form_a_pair(self):
        markets = self.ref["markets"]
        markets.append(dict(key="h2h", outcomes=[markets[0]["outcomes"].pop()]))
        self.skip([game(self.ref, self.other)])

    def test_duplicate_and_incomplete_books(self):
        for bad in (None, 90, float("inf"), 105.5, True, "−110"):
            self.skip([game(self.ref, book("fanduel", 120, bad))])
        self.skip([game(self.ref, self.other, self.other)])
        self.other["markets"][0]["outcomes"][1]["name"] = "Home"
        self.skip([game(self.ref, self.other)])

    def test_valid_game_survives_an_ambiguous_one_and_reversed_order(self):
        self.other["markets"][0]["outcomes"].reverse()
        events = [game(self.ref), game(self.other), game(self.ref, self.other, key="game2")]
        edges = h2h_edges(events)
        self.assertEqual([(e["event_id"], e["outcome"]) for e in edges], [("game2", "Home")])
        self.assertAlmostEqual(edges[0]["edge_pct"] * 100, 4.55, places=2)
        result = notebook(events)["comparison"]
        self.assertEqual(set(result.event_id), {"game2"})
        self.assertEqual(result[result.outcome == "Home"].iloc[0].difference_points, 4.55)

    def test_even_money_ties_keep_original_signs(self):
        result = notebook([game(book("draftkings", -100, -115), book("fanduel", 100, -120))])
        self.assertEqual(set(result["best"].query("outcome == 'Home'").price), {-100, 100})

    def test_incomplete_wrong_sport_or_missing_id_still_fails_in_notebook(self):
        for event in (dict(game(), sport_key="another_sport"), game(self.ref, self.other, key="")):
            with self.assertRaisesRegex(ValueError, "Unexpected sport or missing event ID"):
                notebook([event])
        self.assertEqual(h2h_edges([game(self.ref, self.other, key="")]), [])
