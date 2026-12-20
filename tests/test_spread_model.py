"""Exercise the published cells and the CSV route without credentials."""
import contextlib
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import pandas as pd
from sklearn.linear_model import Ridge

ROOT = Path(__file__).resolve().parents[1]


class SpreadExample(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        notebook = json.loads((ROOT / "04-nba-spread-model.ipynb").read_text())
        cls.demo = {}
        cls.samples = []
        with patch("socket.socket", side_effect=AssertionError("network")):
            for cell in notebook["cells"]:
                if cell["cell_type"] == "code":
                    with contextlib.redirect_stdout(io.StringIO()) as result:
                        exec("".join(cell["source"]), cls.demo)
                    expected = "".join("".join(s["text"]) for s in cell["outputs"])
                    cls.samples.append((result.getvalue(), expected))

    def test_saved_output(self):
        self.assertEqual(len(self.samples), 5)
        for actual, expected in self.samples:
            self.assertEqual(actual, expected)

    def test_csv_reproduces_predictions(self):
        frame = pd.read_csv(ROOT / "examples/fictional/nba_games.csv")
        features = self.demo["features"]
        self.assertEqual(len(features), 6)
        self.assertTrue((frame[features].nunique() > 1).all())
        frame["date"] = pd.to_datetime(frame.date)
        pd.testing.assert_frame_equal(frame, self.demo["df"][frame.columns], check_dtype=False,
                                      check_exact=False, atol=1e-8, rtol=1e-8)
        train = frame[frame.date < "2025-10-01"]
        test = frame[frame.date >= "2025-10-01"]
        self.assertEqual((len(train), len(test)), (240, 120))
        model = Ridge(alpha=1.0).fit(train[features], train.home_score - train.away_score)
        predicted = model.predict(test[features])
        self.assertLess(max(abs(predicted - self.demo["test"].prediction)), 1e-8)

    def test_current_result_cannot_enter_pregame_features(self):
        games = sorted(self.demo["games"])
        build = self.demo["features_before_tip"]
        ref = build(games)
        year, day, home, away, h, a = games[370]
        games[370] = year, day, home, away, h + 20, a
        changed = build(games)
        columns = self.demo["features"]
        pd.testing.assert_frame_equal(
            ref.loc[ref.date <= day, columns], changed.loc[changed.date <= day, columns]
        )
        self.assertFalse(ref[columns].equals(changed[columns]))
        with self.assertRaises(ValueError):
            build(games + [games[370]])

    def test_two_exercises(self):
        net = self.demo["net_dollars"]
        self.assertEqual([net(54, 46, r) for r in (110, 115, 120, 125)], [340, 110, -120, -350])
        settle = self.demo["settle"]
        self.assertEqual([settle(4, s) for s in (-3.5, -4, -4.5)], ["win", "push", "loss"])
