import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import requests

import model


def quote(key):
    return {"key": key, "last_update": "book-clock", "markets": [
        {"key": "h2h", "outcomes": [{"name": "West", "price": 120},
                                    {"name": "East", "price": -130}]}]}


def board(sport="basketball_nba"):
    return {"sport_key": sport, "events_returned": 1, "events": [
        {"sport_key": sport, "id": "g", "home_team": "West", "away_team": "East",
         "bookmakers": [quote("fanduel"), quote("betrivers")]}]}


class PublicPreview(unittest.TestCase):
    def check(self, body, league="nba", status=200, error=None):
        with patch("model.requests.Session") as factory, redirect_stdout(io.StringIO()) as out:
            session = factory.return_value.__enter__.return_value
            session.get.side_effect = error
            session.get.return_value.status_code = status
            session.get.return_value.json.return_value = body
            rc = model.preview(league)
            self.assertFalse(session.trust_env)
            session.get.assert_called_once_with(
                f"https://parlay-api.com/v1/try/{model.PREVIEWS[league]}/odds",
                timeout=10, allow_redirects=False)
        return rc, out.getvalue()

    def test_two_prices_in_team_order_and_market_clocks(self):
        for league, sport in model.PREVIEWS.items():
            data = board(sport)
            market = data["events"][0]["bookmakers"][0]["markets"][0]
            market["outcomes"].reverse()
            market["last_update"] = "market-clock"
            rc, text = self.check(data, league)
            self.assertEqual(rc, 0)
            self.assertEqual(text.count("East -130 / West +120"), 2)
            self.assertIn("market-clock", text)
            self.assertIn("market update unknown", text)
            self.assertNotIn("book-clock", text)
            self.assertEqual(text.count(f"utm_campaign=cli_{league}_board"), 2)
            self.assertEqual(text.count("tier=starter"), 1)
            for interval in (5, 1):
                self.assertIn(f"{20 * 4 * 60 // interval:,} credits", text)

    def test_count_games_with_both_books(self):
        for mutate in ("duplicate", "supplement", "incomplete", "no market", "other book"):
            data = board()
            books = data["events"][0]["bookmakers"]
            if mutate == "duplicate":
                books.append(quote("betrivers"))
            elif mutate == "supplement":
                books[1]["topped_up"] = True
            elif mutate == "incomplete":
                books[0]["markets"][0]["outcomes"].pop()
            elif mutate == "no market":
                books[0]["markets"] = []
            else:
                books[0]["key"] = "other"
            rc, text = self.check(data)
            self.assertEqual(rc, 0)
            self.assertIn("0 of 1", text)
            self.assertNotIn("/signup", text)

    def test_empty_distinct_from_malformed(self):
        empty = dict(board(), events=[], events_returned=0)
        self.assertIn("zero games", self.check(empty)[1])
        for malformed in (None, {}, [], dict(empty, events_returned=1), board("wrong"),
                          dict(board(), events=[None]), dict(board("wrong"), sport_key="basketball_nba")):
            rc, text = self.check(malformed)
            self.assertEqual(rc, 1)
            self.assertIn("unknown", text)
            self.assertNotIn("/signup", text)

    def test_failures_stop(self):
        for opts in ({"status": 429}, {"status": 302}, {"error": requests.Timeout()}):
            rc, text = self.check(board(), **opts)
            self.assertEqual(rc, 1)
            self.assertIn("No retries", text)
            self.assertNotIn("/signup", text)

    def test_original_demo_still_only_fetches_fictional_data(self):
        with patch("model.fetch_sandbox_odds", return_value=[]) as demo, \
                patch("model.requests.Session") as public, redirect_stdout(io.StringIO()) as out:
            model.main()
            demo.assert_called_once_with("basketball_nba")
            public.assert_not_called()
            self.assertIn("--preview nba", out.getvalue())
