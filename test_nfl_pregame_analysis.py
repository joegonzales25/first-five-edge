import unittest
import ast
import json
from pathlib import Path

import pandas as pd

from nfl_pregame_analysis import build_analysis, attach_pregame_analysis


class PregameAnalysisTests(unittest.TestCase):
    def fixture(self):
        games, stats = [], []
        for i in range(6):
            games.append({"game_id": str(i), "season": 2026, "game_type": "REG",
                          "gameday": f"2026-09-{i + 1:02d}", "gametime": "13:00",
                          "away_team": "IND", "home_team": "KC", "away_score": 10, "home_score": 20})
            for team, passing, rushing in (("IND", 100, 50), ("KC", 300, 150)):
                stats.append({"game_id": str(i), "team": team, "season": 2026,
                              "season_type": "REG", "passing_yards": passing, "rushing_yards": rushing})
        return pd.DataFrame(games), pd.DataFrame(stats)

    def test_offense_defense_league_and_last_five(self):
        games, stats = self.fixture()
        result = build_analysis(games, stats, 2026, "IND", "KC", "2026-09-20T12:00Z")
        self.assertEqual(result["teams"]["KC"]["passing"], 300)
        self.assertEqual(result["teams"]["KC"]["passing_allowed"], 100)
        self.assertEqual(result["league"]["passing"], 200)
        self.assertEqual(result["league"]["points"], 15)
        self.assertEqual(result["league"]["games"], 12)
        self.assertEqual(len(result["teams"]["KC"]["last_five"]), 5)
        self.assertEqual(result["teams"]["KC"]["last_five"][0]["date"], "2026-09-06")

    def test_future_and_prior_season_excluded(self):
        games, stats = self.fixture()
        games.loc[5, "gameday"] = "2026-09-21"
        games.loc[4, "season"] = 2025
        result = build_analysis(games, stats, 2026, "IND", "KC", "2026-09-20T12:00Z")
        self.assertEqual(result["teams"]["KC"]["games"], 4)

    def test_discipline_coverage_and_rates(self):
        games, stats = self.fixture()
        stats = stats.assign(penalties=6, penalty_yards=50, attempts=20, carries=28, sacks_suffered=2)
        stats.loc[0, ["penalties", "penalty_yards"]] = [0, 0]
        stats.loc[2, "penalty_yards"] = None
        stats.loc[5, "penalties"] = -1
        slate = pd.DataFrame([{"Season": 2026, "Away": "IND", "Home": "KC", "Status": "Scheduled",
                               "Scheduled Kickoff": "2026-09-20T17:00Z", "Model Margin": 2,
                               "Projected Total": 43, "Challenger Model Margin": -3}])
        result = attach_pregame_analysis(slate, games, stats, now="2026-09-20T12:00Z")
        pd.testing.assert_frame_equal(slate, result[slate.columns])
        p = json.loads(result.iloc[0]["Pregame Analysis"])["teams"]["IND"]["discipline"]
        self.assertEqual((p["games"], p["last_games"], p["paired_games"]), (5, 4, 4))
        self.assertEqual((p["penalties"], p["last_penalties"], p["per_100"]), (4.8, 6, 4.8))
        self.assertEqual((p["yards"], p["last_yards"], p["net_yards"]), (40, 50, -12.5))

    def test_missing_yardage_not_zero(self):
        games, stats = self.fixture()
        stats = stats[stats.team != "IND"]
        result = build_analysis(games, stats, 2026, "IND", "KC", "2026-09-20T12:00Z")
        self.assertIsNone(result["teams"]["IND"]["passing"])
        self.assertIsNone(result["teams"]["KC"]["passing_allowed"])
        self.assertEqual(result["teams"]["IND"]["points"], 10)
        self.assertEqual(result["league"]["passing_games"], 6)

    def test_no_analysis_created_after_kickoff(self):
        games, stats = self.fixture()
        slate = pd.DataFrame([{"Season": 2026, "Away": "IND", "Home": "KC", "Status": "Scheduled",
                               "Scheduled Kickoff": "2026-09-20T17:00Z"}])
        pregame = attach_pregame_analysis(slate, games, stats, now="2026-09-20T16:00Z")
        self.assertIsInstance(pregame.iloc[0]["Pregame Analysis"], str)
        started = attach_pregame_analysis(slate, games, stats, now="2026-09-20T17:00Z")
        self.assertIsNone(started.iloc[0]["Pregame Analysis"])

    def test_streamlit_comparison_renders(self):
        from streamlit.testing.v1 import AppTest
        games, stats = self.fixture()
        analysis = build_analysis(games, stats, 2026, "IND", "KC", "2026-09-20T12:00Z")
        tree = ast.parse(Path(__file__).with_name("app.py").read_text(encoding="utf-8-sig"))
        function = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "render_nfl_pregame_comparison")
        shared = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "render_last_five_results")
        source = ("import streamlit as st\nimport json\nimport pandas as pd\nfrom html import escape\n"
                  "format_snapshot_time = str\nget_row_value = lambda row, key, default: row.get(key, default)\n"
                  + ast.unparse(shared) + "\n" + ast.unparse(function))
        row = {"Away": "IND", "Home": "KC", "Snapshot Status": "Locked", "Pregame Analysis": json.dumps(analysis)}
        rendered = AppTest.from_string(source + "\nrender_nfl_pregame_comparison(" + repr(row) + ")").run()
        self.assertEqual(len(rendered.exception), 0)
        text = "\n".join(item.value for item in rendered.markdown)
        self.assertIn("Pass yards allowed/game", text)
        self.assertIn("300.0 (+100.0)", text)
        self.assertEqual(text.count("| Metric | IND | KC |"), 2)
        self.assertNotIn("| League |", text)
        self.assertNotIn("n=", text)
        self.assertNotIn("n =", "\n".join(item.value for item in rendered.caption))
        self.assertIn("Last 5 Game Results", text)
        from unittest.mock import Mock
        scope = {}
        exec(source, scope)
        scope["st"] = Mock()
        scope["render_nfl_pregame_comparison"](row)
        html = scope["st"].html.call_args.args[0]
        self.assertEqual(html.count('class="last-five-table"'), 2)
        self.assertIn("@ KC", html)
        self.assertIn("vs IND", html)
        self.assertIn("09/06", html)
        self.assertIn("result-win", html)
        self.assertIn("result-loss", html)
        self.assertNotIn("<th>Venue</th>", html)
        tie_html = scope["render_last_five_results"]({"Away Last 5 Results": [{"Result": "T"}]})
        self.assertIn("result-tie", tie_html)
        self.assertIn("Frozen pregame analysis", "\n".join(item.value for item in rendered.caption))
        missing = AppTest.from_string(source + "\nrender_nfl_pregame_comparison({})").run()
        self.assertEqual(len(missing.exception), 0)
        self.assertIn("unavailable", missing.caption[0].value)


if __name__ == "__main__":
    unittest.main()
