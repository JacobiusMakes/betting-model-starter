"""Exercise the two published cells with a private export and a demo board."""
import contextlib
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class HomeSpreads(unittest.TestCase):
    def setUp(self):
        doc = json.loads((ROOT / "04-nba-spread-model.ipynb").read_text())
        cells = {c["id"]: "".join(c["source"]) for c in doc["cells"]}
        self.ns = {}
        with patch("socket.socket", side_effect=AssertionError("network")), \
                contextlib.redirect_stdout(io.StringIO()):
            exec(cells["lines"], self.ns)
            exec(cells["home-board"], self.ns)
        self.read = self.ns["home_lines"]
        self.fixture = self.ns["example"]

    def test_only_home_selections(self):
        self.assertEqual([(str(point), int(price)) for *_, point, price in self.ns["lines"]],
                         [("-3.5", -115), ("-4", -110), ("-4.5", 105)])

    def test_no_moneylines_or_other_leagues(self):
        for replacement in (self.fixture.replace("spreads", "h2h"),
                            self.fixture.replace("basketball_nba", "icehockey_nhl")):
            self.assertEqual(self.read(io.StringIO(replacement)), [])

    def test_reject_ambiguous_or_invalid_quotes(self):
        for bad in (self.fixture.replace("bookB,spreads,Harbor,-4,", "bookA,spreads,Harbor,-3.5,"),
                    self.fixture.replace("Valley,bookC", "East,bookC"),
                    self.fixture.replace("-115", "NaN"),
                    self.fixture.replace("-3.5", "Infinity")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.read(io.StringIO(bad))

    def test_another_game_is_separate(self):
        row = self.fixture.splitlines()[1].replace("game1", "game2")
        lines = self.read(io.StringIO(self.fixture + row + "\n"))
        self.assertEqual([line[0] for line in lines], ["game1", "game1", "game1", "game2"])
