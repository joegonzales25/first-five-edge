import json
import unittest
from unittest.mock import patch

import pandas as pd

from cfb_pregame_analysis import attach_pregame_analysis
from challenger_totals import attach_total_challenger
from test_challenger_totals import games, slate


class CfbSpreadTests(unittest.TestCase):
    def setUp(self):
        self.games = games().assign(season_type="regular", neutral_site=False,
                                    away_classification="FBS", home_classification="FBS",
                                    away_team_id="1", home_team_id="2")
        self.slate = slate().assign(**{"Neutral Site": False, "Game Scope": "Bowl"})

    def forecast(self, stats=None):
        before = attach_total_challenger(self.slate, self.games, "CFB")
        with patch("cfb_pregame_analysis.load_game_stats", return_value=stats or {}):
            after = attach_pregame_analysis(before, "2026-11-01T16:00Z", self.games)
        self.assertEqual(before.iloc[0]["Challenger Total Projection"], after.iloc[0]["Challenger Total Projection"])
        return json.loads(after.iloc[0]["Challenger Total Calculation"]).get("spread")

    def test_discipline_is_context_only(self):
        self.assertEqual(self.forecast(), self.forecast({"1": {"penalties": 20, "penalty_yards": 160},
                                                        "2": {"penalties": 0, "penalty_yards": 0}}))

    def test_forward_only_and_neutral_site(self):
        side = self.forecast()
        self.assertIsNone(side["sack_adjustment"])
        self.assertEqual(side["home"]["games"], 12)
        self.slate["Model Margin"] = -65
        self.slate["Market Context"] = '{"quotes":[{"home_spread":-30}]}'
        self.games = pd.concat([self.games, self.games.assign(game_date_dt=pd.Timestamp("2026-11-01T08:00Z"),
                               game_id=lambda frame: "later" + frame.game_id, away_score=99)])
        self.assertEqual(self.forecast(), side)
        self.slate["Neutral Site"] = True
        self.assertAlmostEqual(self.forecast()["margin"], side["margin"] - 2.5)

    def test_excludes_non_fbs_opponents(self):
        self.games.loc[self.games.away_team.eq("C"), "away_classification"] = "FCS"
        self.games.loc[self.games.home_team.eq("C"), "home_classification"] = "FCS"
        self.assertIsNone(self.forecast())

    def test_adjustments_are_capped_and_use_both_teams(self):
        from cfb_challenger import profile, project
        strong = {"sacks": 6, "attempts": 24, "turnovers": 0}
        weak = {"sacks": 0, "attempts": 24, "turnovers": 4}
        profiles = {"A": profile([(opp, weak, strong) for opp in "BCDE"], 0),
                    "B": profile([(opp, strong, weak) for opp in "ACDE"], 0)}
        side = project(self.slate.iloc[0], profiles, pd.Timestamp("2026-11-01").date())
        self.assertEqual(side["maturity"], "C")
        self.assertEqual(side["margin"], 4.5)
        self.assertEqual(side["home"]["sacks_forced"], .2)
        self.assertEqual(side["home"]["sacks_allowed"], 0)
        self.assertEqual(side["sack_adjustment"], 1)
        self.assertEqual(side["turnover_adjustment"], 1)

    def test_spread_failure_preserves_pregame_analysis(self):
        with patch("cfb_challenger.attach_spreads", side_effect=ValueError("bad sample")):
            self.assertIsNone(self.forecast())
