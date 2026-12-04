"""Regression tests for the two reader-facing notebook entry points."""
import contextlib
import datetime as dt
import io
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

os.environ.setdefault("MPLBACKEND", "Agg")
import matplotlib.pyplot as plt
import requests

ROOT = Path(__file__).resolve().parents[1]


def run_notebook(name, fetch, *, archive=False):
    cells = json.loads((ROOT / name).read_text())["cells"]
    scope = {}
    with patch.dict(os.environ, {"PARLAYAPI_KEY": "fixture-only"}), \
            patch("requests.get", side_effect=fetch) as calls, \
            patch.object(plt, "show"), contextlib.redirect_stdout(io.StringIO()):
        try:
            for cell in cells:
                if cell["cell_type"] == "code":
                    code = "".join(cell["source"])
                    exec(compile(code, name, "exec"), scope)
                    if archive and "USE_ARCHIVE" in scope:
                        scope["USE_ARCHIVE"] = True
        finally:
            plt.close("all")
    return scope, calls


def response(body, status=200):
    reply = requests.Response()
    reply.status_code = status
    reply._content = json.dumps(body).encode()
    return reply


def closing_row(book, **updates):
    day = (dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=1)).isoformat()
    return dict({"bookmaker": book, "sport_key": "basketball_nba", "game_date": day,
                 "commence_time": day + "T19:00:00Z", "home_team": "Home", "away_team": "Away",
                 "home_odds": -110, "away_odds": -110, "home_score": 98, "away_score": 96}, **updates)


class TestClosingPrices(unittest.TestCase):
    def test_default_uses_no_network_even_with_saved_key(self):
        scope, calls = run_notebook("02-backtest-clv.ipynb", AssertionError)
        calls.assert_not_called()
        self.assertEqual(len(scope["df"]), 960)
        self.assertEqual(len(scope["baseline"]), 240)
        self.assertGreater(len(scope["settled"]), 0)

    def archive(self, body, status=200):
        def get(url, **kwargs):
            self.assertEqual(url, "https://parlay-api.com/v1/historical/sports/basketball_nba/closing-odds")
            self.assertEqual(kwargs["headers"], {"X-API-Key": "fixture-only"})
            self.assertNotIn("fixture-only", str(kwargs["params"]))
            self.assertIs(kwargs["allow_redirects"], False)
            return response(body, status)
        scope, calls = run_notebook("02-backtest-clv.ipynb", get, archive=True)
        self.assertEqual(calls.call_count, 1)
        return scope

    def test_one_archive_request_uses_header_and_matches_scores(self):
        scope = self.archive([closing_row("draftkings"), closing_row("fanduel", home_odds=130)])
        self.assertEqual(len(scope["settled"]), 1)
        self.assertAlmostEqual(scope["settled"].iloc[0].pnl_units, 1.3)

    def test_empty_archive_completes_without_an_observation(self):
        scope = self.archive([])
        self.assertTrue(scope["baseline"].empty)
        self.assertTrue(scope["settled"].empty)

    def test_duplicate_reference_or_missing_start_cannot_pair(self):
        valid = closing_row("draftkings")
        comp = closing_row("fanduel", home_odds=130)
        for rows in ([valid, valid, comp], [valid, dict(comp, commence_time=None)]):
            with self.subTest(rows=rows):
                self.assertTrue(self.archive(rows)["bets"].empty)

    def test_disputed_score_cannot_settle(self):
        scope = self.archive([closing_row("draftkings"), closing_row("fanduel", home_odds=130, away_score=101)])
        self.assertEqual(len(scope["bets"]), 1)
        self.assertTrue(scope["settled"].empty)

    def test_wrong_sport_or_date_and_redirect_stop(self):
        for body, status in [([closing_row("draftkings", sport_key="baseball_mlb")], 200),
                             ([closing_row("draftkings", game_date="2000-01-01")], 200),
                             ([], 302), ([], 403)]:
            with self.subTest(body=body, status=status), self.assertRaises((ValueError, RuntimeError)):
                self.archive(body, status)


class TestSandbox(unittest.TestCase):
    def board(self, events, props=None):
        def get(url, **kwargs):
            self.assertTrue(url.startswith("https://parlay-api.com/v1/sandbox/sports"))
            result = []
            if url.endswith("/odds"):
                result = events
            elif url.endswith("/props"):
                result = props if props is not None else {"sport_key": "basketball_nba", "count": 0, "props": []}
            return response(result)
        return run_notebook("01-fetch-odds.ipynb", get)[0]

    def test_empty_board_and_props(self):
        scope = self.board([])
        self.assertTrue(scope["comparison"].empty)
        self.assertTrue(scope["props"].empty)

    def test_repeated_teams_and_tied_prices_keep_identity(self):
        def event(event_id, odds):
            books = []
            for key in ["draftkings", "fanduel"]:
                markets = [{"key": "h2h", "outcomes": [{"name": "A", "price": odds}, {"name": "B", "price": -120}]}]
                books.append({"key": key, "markets": markets})
            return {"id": event_id, "sport_key": "basketball_nba", "home_team": "A", "away_team": "B", "bookmakers": books}
        scope = self.board([event("g1", 110), event("g2", 130)])
        self.assertEqual(len(scope["best"]), 8)
        self.assertEqual(len(scope["comparison"]), 4)
        self.assertEqual(set(scope["best"].event_id), {"g1", "g2"})

    def test_invalid_prop_count_is_reported(self):
        with self.assertRaises(ValueError):
            self.board([], {"sport_key": "basketball_nba", "count": 1, "props": []})
