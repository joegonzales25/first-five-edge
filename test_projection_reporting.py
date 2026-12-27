import io
import unittest

import pandas as pd
from streamlit.testing.v1 import AppTest

from daily_reports import build_bundle, model_rows
from projection_reporting import SPORTS, projection_detail, matched_projections, performance_summary
from test_daily_reports import saved, record, frame, NOW


class ProjectionTests(unittest.TestCase):
    def test_targets_and_winner_are_independent(self):
        for sport in SPORTS:
            with self.subTest(sport=sport):
                rows = (model_rows(sport, saved(market="Full Game")) +
                        model_rows(sport, saved(market="Scoring Environment"))
                        if sport == "CFB" else model_rows(sport, saved()))
                detail = projection_detail(frame(rows + [record()]))
                scores = performance_summary(detail).set_index("Component")
                self.assertEqual(scores.loc["Game", "Winner %"], 100)
                self.assertEqual(scores.loc["Game", "Hit %"], 0)
                self.assertEqual(scores.loc["Game", "MAE"], 2)
                self.assertEqual(scores.loc["Total", "Bias"], 7)
                self.assertEqual(len(scores), 2)

    def test_half_exact_away_and_tie(self):
        rows = model_rows("NFL", saved(home_score=19, projected_total=38, first_half_margin=-3,
                                       away_first_half=10, home_first_half=7, first_half_version="half1"))
        scores = performance_summary(projection_detail(frame(rows))).set_index("Component")
        self.assertEqual(scores.loc["Game", "Winner Graded"], 0)
        self.assertEqual(scores.loc["Total", "Hits"], 1)
        self.assertEqual(scores.loc["Half", "Hits"], 1)
        self.assertEqual(scores.loc["Half", "Half Version"], "half1")
        self.assertEqual(scores.loc["Half", "MAE"], 0)
        for changes in (dict(status="In Progress"), dict(home_score=None), dict(snapshot_status="Pregame"),
                        dict(model_margin=0, projected_total=None)):
            self.assertTrue(projection_detail(frame(model_rows("NFL", saved(**changes)))).empty)
        self.assertTrue(projection_detail(frame(model_rows("CFB", saved(market="First Half")))).empty)

    def test_matched_only_same_game_scores_version_and_component(self):
        rows = model_rows("CBB", saved(challenger_status="Tracked", challenger_model_version="test",
                                       challenger_model_margin=-1))
        paired = matched_projections(projection_detail(frame(rows)))
        self.assertEqual(paired["Target Result"].tolist(), ["Loss", "Loss"])
        self.assertEqual(paired["Bias"].tolist(), [2, -3])
        for change in ({"Home Score": 22}, {"Market Version": "other"}, {"Game ID": "2"}):
            self.assertTrue(matched_projections(projection_detail(frame(rows[:2] + [{**rows[2], **change}]))).empty)
        self.assertTrue(matched_projections(projection_detail(frame(rows + [rows[0]]))).empty)

    def test_weekly_package_includes_three_distinct_reports(self):
        rows = model_rows("NBA", saved(model_margin=1.18, projected_total=48.94, away_score=22, home_score=27))
        challenger = {**rows[1], "Market": "Total", "Model": "v2", "Model Track": "Challenger",
                      "Model Name": "Challenger", "Model Projection": 50.14, "Evaluation Basis": "Projection error"}
        files = build_bundle([*rows, challenger, record()], [], "2026-12-28", "Weekly", NOW)["files"]
        for window in ("period", "rolling_30", "season"):
            def read(name):
                return pd.read_csv(io.StringIO(files[f"{window}_{name}.csv"]))
            self.assertEqual(read("model_performance")["Graded"].sum(), 3)
            self.assertEqual(read("model_vs_market")["Losses"].sum(), 1)
            self.assertEqual(sorted(read("model_vs_challenger")["Hit %"]), [0, 100])

    def test_sport_report_switch(self):
        for sport in SPORTS:
            app = AppTest.from_string(f"""
import reports_ui
import pandas as pd
from test_daily_reports import saved
from daily_reports import model_rows
rows = model_rows("{sport}", saved(market="Full Game", challenger_status="Tracked",
                                   challenger_model_version="2", challenger_model_margin=1))
from unittest.mock import patch
with patch.object(reports_ui, "stored_projections", return_value=reports_ui.projection_detail(pd.DataFrame(rows))):
    reports_ui.performance_view("{sport}")
""").run()
            self.assertEqual(app.segmented_control[0].value, "Model Performance")
            app.selectbox[0].select("All").run()
            self.assertFalse(app.exception)
            self.assertEqual(app.dataframe[0].value.iloc[0]["Sport"], sport)
            self.assertGreaterEqual(len(app.get("download_button")), 2)

    def test_weekly_notes_use_matching_games_and_flag_unavailable_sports(self):
        rows = model_rows("NFL", saved(challenger_status="Tracked", challenger_model_version="v2",
                                        challenger_model_margin=2))
        health = [{"Sport": "NBA", "Read Status": "Unavailable (Timeout)"}]
        files = build_bundle([*rows, record()], health, "2026-12-28", "Weekly", NOW)["files"]
        review = files["review_nfl.md"]
        self.assertIn("H 0-1 (0.0%)", review)
        self.assertIn("Challenger MAE was 2.00 points lower", review)
        self.assertIn("Spread: 0-1 (0.0%)", review)
        self.assertIn("History unavailable", files["review_nba.md"])
        self.assertIn("No graded projections", files["review_wnba.md"])
        self.assertTrue(files["review.md"].endswith(files["executive_summary.md"]))
        self.assertIn("vs market (Spread): 0-1", files["executive_summary.md"])
        self.assertNotIn("executive_summary.md", build_bundle([], [], "2026-12-28", "Daily", NOW)["files"])
