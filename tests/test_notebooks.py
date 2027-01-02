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

    def test_two_closing_benchmarks(self):
        scope, calls = run_notebook("02-backtest-clv.ipynb", AssertionError)
        calls.assert_not_called()
        self.assertAlmostEqual(scope["posted_gap"] * 100, 2.44, places=2)
        self.assertAlmostEqual(scope["adjusted_gap"] * 100, -2.17, places=2)
        quote = self.archive([closing_row("draftkings"), closing_row("fanduel", home_odds=130)])
        row = quote["bets"].iloc[0]
        self.assertAlmostEqual(row.prob_clv_pts, (0.5 - 1 / 2.3) * 100)
        self.assertAlmostEqual(row.decimal_clv_pct, 15)
        self.assertAlmostEqual(row.quoted_gap_pct, (2.3 / (1 + 100 / 110) - 1) * 100)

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

    def test_aliases_restore_cross_book_pairs_and_keep_the_source(self):
        for key in ("draftkings_an", "draftkings_espn"):
            scope = self.archive([closing_row(key), closing_row("fanduel_an", home_odds=130)])
            self.assertEqual(len(scope["settled"]), 1)
            row = scope["bets"].iloc[0]
            self.assertEqual((row.book, row.source_key, row.reference_key), ("fanduel", "fanduel_an", key))
            self.assertEqual(scope["df"].iloc[0].bookmaker, key)

    def test_same_book_never_competes_against_itself(self):
        ref = closing_row("draftkings")
        other = closing_row("fanduel", home_odds=130)
        for rows in ([ref, closing_row("draftkings_an", home_odds=130)],
                     [ref, closing_row("draftkings_espn"), other],
                     [ref, other, closing_row("fanduel_an", home_odds=130)],
                     [ref, closing_row("unlisted_an", home_odds=130)]):
            with self.subTest(rows=rows):
                self.assertTrue(self.archive(rows)["bets"].empty)

    def test_archive_plan_boundaries_and_private_links(self):
        from urllib.parse import parse_qs, urlsplit
        scope, calls = run_notebook("02-backtest-clv.ipynb", AssertionError)
        today = dt.date(2026, 12, 22)
        for days, tier in [(1, "free"), (2, "free"), (3, "starter"), (7, "starter"),
                           (8, "pro"), (30, "pro"), (31, "business"), (90, "business"),
                           (91, "enterprise"), (365, "enterprise"), (366, "scale"), (3650, "scale")]:
            date = (today - dt.timedelta(days=days)).isoformat()
            chosen, plan, url = scope["plan_date"](date, today)
            self.assertEqual((chosen, plan), (date, tier))
            parts = urlsplit(url)
            self.assertEqual((parts.scheme, parts.netloc, parts.path), ("https", "parlay-api.com", "/signup"))
            expected = {"utm_source": ["github"], "utm_medium": ["model_notebook"],
                        "utm_campaign": ["nba_close_date"], "utm_content": [tier]}
            if tier != "free":
                expected.update(tier=[tier], billing_interval=["month"])
            self.assertEqual(parse_qs(parts.query), expected)
        self.assertEqual(scope["plan_date"](None, today)[0], "2026-12-21")
        self.assertEqual(scope["plan_date"]("2000-01-01", today)[1:], (None, None))
        for bad in ("", False, "2026-02-30", "20261221", "2026-12-22", "2026-12-23", "2026-12-20T12:00Z"):
            with self.assertRaises(ValueError):
                scope["plan_date"](bad, today)
        calls.assert_not_called()

    def test_string_switch_cannot_trigger_an_archive_call(self):
        settings = json.loads((ROOT / "02-backtest-clv.ipynb").read_text())["cells"][3]
        code = "".join(settings["source"]).replace("USE_ARCHIVE = False", 'USE_ARCHIVE = "False"')
        with patch("requests.get") as get, self.assertRaises(ValueError):
            exec(code, {})
        get.assert_not_called()

    def test_one_explicit_game_date_on_the_wire(self):
        scope, calls = run_notebook("02-backtest-clv.ipynb", AssertionError)
        day = (dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=14)).isoformat()
        scope["ARCHIVE_DATE"] = day
        with patch.dict(os.environ, {"PARLAYAPI_KEY": "fixture-only"}), \
                patch("requests.get", return_value=response([])) as get:
            scope["fetch_archive"]()
            self.assertEqual(get.call_count, 1)
            self.assertEqual(get.call_args.kwargs["params"]["date"], day)
            scope["ARCHIVE_DATE"] = "not-a-date"
            with self.assertRaises(ValueError):
                scope["fetch_archive"]()
            self.assertEqual(get.call_count, 1)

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

    def test_start_times_minutes_apart_are_one_game(self):
        ref = closing_row("draftkings")
        day = ref["game_date"]
        near = closing_row("fanduel", home_odds=130, commence_time=day + "T18:44:00Z")
        self.assertEqual(len(self.archive([ref, near])["settled"]), 1)
        later = closing_row("fanduel", home_odds=130, commence_time=day + "T23:00:00Z")
        self.assertTrue(self.archive([ref, later])["bets"].empty)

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

    def test_reruns_cannot_reuse_old_prices_or_reports(self):
        name = "02-backtest-clv.ipynb"
        cells = json.loads((ROOT / name).read_text())["cells"]
        def code(i):
            return "".join(cells[i]["source"])

        for step in ("settings", "refusal", "new page"):
            with self.subTest(step=step), contextlib.redirect_stdout(io.StringIO()):
                scope, _ = run_notebook(name, AssertionError)
                scope["USE_ARCHIVE"] = True
                if step == "settings":
                    with self.assertRaises(ValueError):
                        exec(code(3).replace("ARCHIVE_DATE = None", 'ARCHIVE_DATE = "bad"'), scope)
                else:
                    reply = response([], 403 if step == "refusal" else 200)
                    with patch.dict(os.environ, {"PARLAYAPI_KEY": "fixture-only"}), \
                            patch("requests.get", return_value=reply) as get:
                        if step == "refusal":
                            with self.assertRaises(RuntimeError):
                                exec(code(5), scope)
                        else:
                            exec(code(5), scope)
                            self.assertTrue(scope["df"].empty)
                        get.assert_called_once()
                if step != "new page":
                    self.assertIsNone(scope["df"])
                    self.assertIsNone(scope["DATA_SOURCE"])
                    with self.assertRaises(RuntimeError):
                        exec(code(7), scope)
                for key in ("eligible", "baseline", "soft", "bets", "settled", "order"):
                    self.assertIsNone(scope[key])
                for index in (9, 11, 12):
                    with self.assertRaises(RuntimeError):
                        exec(code(index), scope)

    def test_actionable_refusals_without_echo_or_retry(self):
        scope, _ = run_notebook("02-backtest-clv.ipynb", AssertionError)
        for result, hint, campaign in [
            (response({"detail": {"error": "HISTORICAL_LIMIT"}}, 403), "recent", "nba_close_window"),
            (response({"error": "CREDIT_LIMIT_REACHED"}, 403), "balance", "nba_close_balance"),
            (response({"detail": {"error": "OUT_OF_USAGE_CREDITS"}}, 403), "balance", "nba_close_balance"),
            (response({"detail": {"error": ["fixture-only"]}}, 403), "403", None),
            (response({"detail": {"error": "INSUFFICIENT_CREDITS"}}, 403), "balance", "nba_close_balance"),
            (response({"detail": "fixture-only"}, 403), "403", None),
            (response({}, 429), "Retry-After", None),
            (requests.Timeout("fixture-only"), "incomplete", None),
        ]:
            with self.subTest(hint=hint), patch.dict(os.environ, {"PARLAYAPI_KEY": "fixture-only"}), \
                    patch("requests.get", side_effect=[result]) as get, \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                with self.assertRaises(RuntimeError) as err:
                    scope["fetch_archive"]()
                get.assert_called_once()
                text = str(err.exception) + out.getvalue()
                self.assertIn(hint, text)
                self.assertNotIn("fixture-only", text)
                if campaign:
                    self.assertIn("utm_campaign=" + campaign, text)
                    self.assertIn("https://parlay-api.com/upgrade", text)
                else:
                    self.assertNotIn("/upgrade", text)

    def test_report_charge_only_from_valid_header(self):
        scope, _ = run_notebook("02-backtest-clv.ipynb", AssertionError)
        for value, expected in (("10", "10"), ("0", "0"), ("fixture-only", "unknown"), (None, "unknown")):
            reply = response([closing_row("draftkings")])
            if value is not None:
                reply.headers["X-Requests-Last"] = value
            with patch.dict(os.environ, {"PARLAYAPI_KEY": "fixture-only"}), \
                    patch("requests.get", return_value=reply), contextlib.redirect_stdout(io.StringIO()) as out:
                scope["fetch_archive"]()
                self.assertIn("Credits charged for this request: " + expected, out.getvalue())
                self.assertNotIn("fixture-only", out.getvalue())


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

    def test_prop_list_answer_is_read(self):
        row = dict(player="Example", bookmaker="book", market_key="player_points",
                   line=19.5, over_price=105, under_price=-115)
        scope = self.board([], [row])
        self.assertEqual(list(scope["paired"].line), [19.5])

    def test_invalid_prop_count_is_reported(self):
        with self.assertRaises(ValueError):
            self.board([], {"sport_key": "basketball_nba", "count": 1, "props": []})

    def test_conventional_prop_pairs_are_checked_before_power_devig(self):
        row = dict(player="Example", bookmaker="book", market_key="player_points",
                   line=19.5, over_price=105, under_price=-115)
        updates = [{}, {"under_price": -85}, {"under_price": 95}, {"over_price": None},
                   {"line": None}, {"player": "  "}, {"sport_key": "other"},
                   {"over_price": "-110"}, {"over_price": 110.5},
                   {"over_price": -100, "under_price": 100, "line": 20.5}]
        data = [dict(row, **change) for change in updates]
        scope = self.board([], {"sport_key": "basketball_nba", "count": len(data), "props": data})
        self.assertEqual(list(scope["paired"].line), [19.5, 20.5])
        self.assertEqual(scope["props"].loc[1, "under_price"], -85)
        self.assertEqual(len(scope["skipped"]), 8)
        self.assertEqual(scope["paired"].iloc[1].fair_over, 0.5)
        self.assertEqual(scope["skipped"].excluded_for.tolist().count("nonstandard price"), 4)

    def test_no_usable_props_keeps_the_budget_available(self):
        row = dict(player="Example", bookmaker="book", market_key="player_points",
                   line=19.5, over_price=105, under_price=-85)
        scope = self.board([], {"sport_key": "basketball_nba", "count": 1, "props": [row]})
        self.assertTrue(scope["paired"].empty)
        self.assertEqual((scope["page_count"], scope["credits"], scope["fit"]), (480, 1440, "Starter"))

    def test_prop_budget_counts_partial_intervals_and_multiple_pages(self):
        budget = self.board([])["prop_budget"]
        self.assertEqual(budget(10, 10, 1), (240, 720, "Free"))
        self.assertEqual(budget(5, 10, 2), (960, 2880, "Starter"))
        self.assertEqual(budget(7, 1, 1), (35, 105, "Free"))
        self.assertEqual(budget(1, 30, 1), (7200, 21600, "Pro"))
        self.assertTrue(budget(1, 30, 5)[2].startswith("Above Pro"))
        for values in ((0, 10, 1), (True, 1, 1), (5, 32, 1), (5, 10, -1), (1, 1, 1.5)):
            with self.assertRaises(ValueError):
                budget(*values)
