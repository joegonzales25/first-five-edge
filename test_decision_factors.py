import json
import unittest
from datetime import date
from unittest.mock import patch

import pandas as pd

from basketball_cards import encode_card_context, basketball_cards
from decision_factor_ui import factor_table
from decision_factors import challenger, college_football, rolling
from test_nba_analysis import game
import daily_reports


class FactorTests(unittest.TestCase):
    def test_rolling_snapshots(self):
        import nba_agent, wnba_agent, cbb_agent
        history = pd.DataFrame([game(i, f"2026-12-{i:02d}T23:00Z", away_score=92+i)
                                for i in range(1, 10)])
        for sport, agent in (("NBA", nba_agent), ("CBB", cbb_agent), ("WNBA", wnba_agent)):
            with self.subTest(sport=sport), patch.object(agent, f"load_{sport.lower()}_current_season", return_value=history):
                slate, _ = agent.build_current_slate(slate_date=date(2026, 12, 9))
                row = slate.iloc[0]
                saved = {"game_id": "9", "away_team": "Alpha", "home_team": "Beta",
                         "card_context": encode_card_context(row)}
                data = basketball_cards(sport, [saved], []).iloc[0]["Decision Factors"]
                self.assertEqual(data["Game"]["pairs"]["Prior games"], [8, 8])
                self.assertEqual(data["Game"]["pairs"]["Points scored"], [96.5, 100])
                for key, field in (("Game", "Model Margin"), ("Total", "Projected Total")):
                    self.assertAlmostEqual(sum(data[key]["points"].values()), row[field], delta=.005001)

    def test_football_ratings(self):
        import nfl_backtest as nfl
        import cfb_agent as cfb
        states = [nfl.TeamState(games=1, points_for=n, points_against=20, margin=n-20,
                                recent_margins=[n-20]) for n in (10, 24)]
        ratings = [nfl.rating_for(s, 22) for s in states]
        config = nfl.ModelConfig()
        qb = rolling(states, ratings, 44, 2, -1, config, [7, 6])
        self.assertAlmostEqual(sum(qb["Game"]["points"].values()), ratings[1]-ratings[0]+2-config.rest_weight)
        self.assertAlmostEqual(sum(qb["Total"]["points"].values()), 37*.72 + 44*.28)
        states = [cfb.TeamState(prior_games=8, games=3, current_rating=1550), cfb.TeamState()]
        college = college_football(states, 52, 0, 25)
        self.assertEqual(college["Game"]["pairs"]["Prior weight"], [.5, 0])
        self.assertEqual(college["Game"]["points"]["Rating gap"], -1)

    def test_display_escapes_and_does_not_color_pace(self):
        data = {"pairs": {"Pace": [60, 70], "Points allowed": [80, 85], "Recent margin": [None, 2]},
                "points": {"Venue": -2}}
        html = factor_table({"Away": "<A>", "Home": "H"}, data, "Game")
        self.assertEqual(html.count('class="preferred"'), 1)
        self.assertIn('class="preferred">80', html)
        self.assertIn("&lt;A&gt; +2.00", html)
        self.assertIn("&mdash;", html)
        self.assertFalse(factor_table({}, "broken", "Total"))

    def test_total_defense_belongs_to_other_team(self):
        data = challenger("NFL", "Total", dict(league_away_points=20, league_home_points=22,
            away_offense=2, home_offense=3, away_opponent_defense=1, home_opponent_defense=-2,
            projected_away_points=23, projected_home_points=23))
        self.assertEqual(data["pairs"]["Adjusted defense"], [-2, 1])
        self.assertEqual(sum(data["points"].values()), 46)

    def test_weekly_only_reconciled_graded_predictions(self):
        from test_daily_reports import saved, NOW
        data = {"Game": {"points": {"Venue": 2, "Rating": 2}}, "Total": {"points": {"League": 1}}}
        rows = daily_reports.model_rows("NFL", saved(decision_factors=json.dumps(data)))
        rows += daily_reports.model_rows("NBA", saved(card_context=json.dumps({"Decision Factors": data})))
        rows += daily_reports.model_rows("CFB", saved(market="Full Game", decision_factors=json.dumps(data["Game"])))
        rows += daily_reports.model_rows("NFL", saved(game_id="old"))
        files = daily_reports.build_bundle(rows, [], "2026-12-28", "Weekly", NOW)["files"]
        self.assertIn("1 of 4 graded projections", files["review_nfl.md"])
        self.assertIn("1 of 2 graded projections", files["review_nba.md"])
        self.assertIn("1 of 1 graded projections", files["review_cfb.md"])
        self.assertIn("Venue | Home | +2.00 | 0-1", files["review_nfl.md"])
        self.assertNotIn("League", files["decision_factors.csv"])
