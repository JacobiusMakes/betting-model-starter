"""Run the actual public notebook with fictional inputs and no network."""
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

NB = Path(__file__).resolve().parents[1] / "03-nba-odds-margin.ipynb"
CELLS = [c for c in json.loads(NB.read_text(encoding="utf-8"))["cells"] if c["cell_type"] == "code"]


def market(key, away=-120, home=-120, stamp="2026-01-01T00:00:00Z"):
    outcomes = [{"name": "Owls", "price": home}, {"name": "Comets", "price": away}]
    return {"key": key, "markets": [{"key": "h2h", "last_update": stamp, "outcomes": outcomes}]}


def sample(*books):
    game = {"id": "demo", "sport_key": "basketball_nba", "away_team": "Comets",
            "home_team": "Owls", "bookmakers": list(books)}
    return {"events_returned": 1, "sport_key": "basketball_nba", "events": [game]}


class MarginNotebook(unittest.TestCase):
    def setUp(self):
        self.scope = {}
        self.addCleanup(patch.stopall)
        patch("socket.socket", side_effect=AssertionError("unexpected network")).start()
        for cell in CELLS:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                exec("".join(cell["source"]), self.scope)
            self.assertEqual(out.getvalue(), "".join("".join(s["text"]) for s in cell["outputs"]))

    def report(self, board):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.scope["compare"](board)
        return out.getvalue()

    def test_worked_example(self):
        split = self.scope["split_market"]
        self.assertAlmostEqual(split(-120, -120)[1], 1 / 11)
        self.assertAlmostEqual(split(-105, -105)[1], 1 / 41)
        self.assertEqual(split(-120, -120)[2], split(-105, -105)[2])
        self.assertAlmostEqual(split(120, -140)[2], 60 / 137)

    def test_unordered_teams_and_offset_market_clock(self):
        other = market("fanduel", 120, -140, "2025-12-31T19:00:27-05:00")
        other["markets"][0]["outcomes"].reverse()
        text = self.report(sample(market("draftkings"), other))
        self.assertIn("6.20 percentage points", text)
        self.assertIn("27 seconds", text)

    def test_unusable_markets_keep_game(self):
        for mutation in ("missing", "duplicate", "duplicate_market", "wrong_team", "one_side"):
            second = market("fanduel")
            pair = [market("draftkings"), second]
            if mutation == "missing":
                pair.pop()
            if mutation == "duplicate":
                pair.append(second)
            if mutation == "duplicate_market":
                second["markets"] *= 2
            if mutation == "wrong_team":
                second["markets"][0]["outcomes"][0]["name"] = "Foxes"
            if mutation == "one_side":
                second["markets"][0]["outcomes"].pop()
            text = self.report(sample(*pair))
            self.assertIn("Comets at Owls", text)
            self.assertIn("Gap unavailable", text)
            self.assertNotIn("Adjusted gap:", text)

    def test_invalid_clocks_and_prices(self):
        for bad in (None, "", "2026-02-31T14:30:00Z", "2026-01-01T12:00:00", "2026-01-01T12:00:00+10:76"):
            self.assertIn("Gap unavailable", self.report(sample(market("draftkings"), market("fanduel", stamp=bad))))
        for price in (None, "120", True, 75, 0, -3):
            self.assertIn("Gap unavailable", self.report(sample(market("draftkings"), market("fanduel", price))))

    def test_empty_and_invalid_boards(self):
        board = sample()
        self.assertEqual(self.report(dict(board, events=[], events_returned=0)), "0 games in the saved response\n")
        for bad in (None, {}, dict(board, sport_key="other"), dict(board, events_returned=2),
                    dict(board, events_returned=2, events=board["events"] * 2)):
            with self.assertRaises(ValueError):
                self.report(bad)

    def test_saved_file_switch(self):
        with tempfile.TemporaryDirectory() as folder:
            previous = os.getcwd()
            try:
                os.chdir(folder)
                Path("board.json").write_text(json.dumps(sample(market("draftkings"), market("fanduel"))))
                code = "".join(CELLS[-1]["source"]).replace("USE_SAVED_BOARD = False", "USE_SAVED_BOARD = True")
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    exec(code, self.scope)
                self.assertIn("Adjusted gap: 0.00", out.getvalue())
            finally:
                os.chdir(previous)
