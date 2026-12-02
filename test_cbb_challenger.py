import json
import sqlite3
import unittest
from unittest.mock import patch

import pandas as pd

from cbb_challenger import VERSION, attach_challenger
from cbb_model_history import (
    fetch_rows, init_db, insert_prediction, prediction_values,
    reconcile_cbb_results, record_cbb_history,
)
from market_forward import init_market_db, market_report, persist_market_row
from performance_reporting import cbb_report_details, paired_market_summary
from test_cfb_market import context, game


def historical(home, away, margin, index, **changes):
    return {"game_id": str(index), "home_team": home, "away_team": away,
            "home_score": 80 + margin, "away_score": 80,
            "game_date_dt": pd.Timestamp("2026-11-01T20:00Z") + pd.Timedelta(days=index),
            "completed": True, "neutral_site": True, **changes}


def schedule():
    rows = []
    for index in range(6):
        rows.append(historical("Strong", f"Opp{index}", 15, index))
        rows.append(historical("Weak", f"Opp{index}", -15, index + 7))
    return pd.DataFrame(rows)


def slate_row(**changes):
    return {"Away": "Weak", "Home": "Strong", "Rest Edge": 0,
            "Neutral Site": True, **changes}


class ChallengerCalculationTests(unittest.TestCase):
    def forecast(self, games=None, **changes):
        return attach_challenger(pd.DataFrame([slate_row(**changes)]),
                                 schedule() if games is None else games, "2026-11-20").iloc[0]

    def test_shrinks_small_samples_and_records_reproducible_components(self):
        row = self.forecast()
        self.assertEqual(row["Challenger Status"], "Tracked")
        self.assertGreater(row["Challenger Model Margin"], 0)
        self.assertLess(row["Challenger Model Margin"], 30)
        calculation = json.loads(row["Challenger Calculation"])
        expected = calculation["home_rating"] - calculation["away_rating"]
        self.assertAlmostEqual(row["Challenger Model Margin"], round(expected, 2))
        self.assertEqual(calculation["training_before_et"], "2026-11-20")
        self.assertEqual(calculation["training_games"], 12)
        self.assertEqual(row["Challenger Model Version"], VERSION)

    def test_same_day_future_and_incomplete_games_cannot_change_forecast(self):
        original = self.forecast()
        extra = pd.DataFrame([
            historical("Weak", "Strong", 100, 100, game_date_dt=pd.Timestamp("2026-11-20T05:01Z")),
            historical("Weak", "Strong", 100, 101, game_date_dt=pd.Timestamp("2026-11-21T20:00Z")),
            historical("Weak", "Strong", 100, 102, completed=False),
        ])
        changed = self.forecast(pd.concat([schedule(), extra], ignore_index=True))
        self.assertEqual(original["Challenger Model Margin"], changed["Challenger Model Margin"])
        self.assertEqual(original["Challenger Calculation"], changed["Challenger Calculation"])

    def test_blowouts_are_clipped_and_rest_is_capped(self):
        histories = schedule()
        histories.loc[histories.home_team.eq("Strong"), "home_score"] = 115
        clipped = self.forecast(histories)
        histories.loc[histories.home_team.eq("Strong"), "home_score"] = 180
        self.assertEqual(clipped["Challenger Model Margin"], self.forecast(histories)["Challenger Model Margin"])
        calculation = json.loads(self.forecast(**{"Rest Edge": 100})["Challenger Calculation"])
        self.assertEqual(calculation["rest_days_capped"], 3)
        self.forecast(**{"Rest Edge": float("nan")})

    def test_missing_history_is_not_tracked_and_duplicate_events_do_not_count(self):
        row = self.forecast(schedule().head(4))
        self.assertEqual(row["Challenger Status"], "Insufficient history")
        self.assertIsNone(row["Challenger Model Margin"])
        self.assertEqual(self.forecast(pd.concat([schedule(), schedule()]))["Challenger Model Margin"],
                         self.forecast()["Challenger Model Margin"])

    def test_opponent_strength_changes_rating_despite_equal_raw_margins(self):
        rows = []
        for i in range(6):
            rows += [historical("A", f"S{i}", 10, i), historical("B", f"W{i}", 10, i + 6),
                     historical(f"S{i}", f"W{i}", 30, i + 12)]
        row = self.forecast(pd.DataFrame(rows), Away="B", Home="A")
        self.assertGreater(row["Challenger Model Margin"], 0)

    def test_baseline_slate_values_are_unchanged(self):
        from cbb_agent import build_current_slate
        history = schedule().assign(season=2027, status="Final", home_rest=2, away_rest=2)
        upcoming = historical("Strong", "Weak", 0, 99,
                              game_date_dt=pd.Timestamp("2026-11-20T20:00Z"), completed=False,
                              season=2027, status="Scheduled", home_rest=2, away_rest=2)
        games = pd.concat([history, pd.DataFrame([upcoming])], ignore_index=True)
        with patch("cbb_agent.load_cbb_current_season", return_value=games):
            actual, _ = build_current_slate(slate_date="2026-11-20")
            with patch("cbb_agent.attach_challenger", side_effect=lambda slate, *_: slate):
                baseline, _ = build_current_slate(slate_date="2026-11-20")
        pd.testing.assert_frame_equal(actual[baseline.columns], baseline)


class ChallengerStorageTests(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        init_db(self.connection)
        init_market_db(self.connection)
        self.now = "2026-11-14T13:00:00Z"
        self.row = {**game(), "Game": "Away @ Home", "Home": "Home", "Away": "Away",
                    "Sort Date": "2026-11-15T00:30Z", "Model Margin": 8,
                    "Projected Total": 49, "League Total Baseline": 45,
                    "Side Edge": "Home Edge", "Predicted Winner": "Home", "Confidence": "C",
                    "Scoring Edge": "High Scoring Environment", "Challenger Model Version": VERSION,
                    "Challenger Status": "Tracked", "Challenger Model Margin": -7,
                    "Challenger Confidence": "C", "Challenger Predicted Winner": "Away",
                    "Challenger Side Edge": "Away Edge", "Challenger Calculation": '{"ridge":8}'}

    def tearDown(self):
        self.connection.close()

    def saved(self):
        return dict(self.connection.execute("SELECT * FROM cbb_model_history").fetchone())

    def record(self, row=None, now=None):
        with patch("cbb_model_history.connect", return_value=self.connection), \
                patch("cbb_model_history.utc_now", return_value=now or self.now), \
                patch("cbb_model_history.fetch_completed_scores", return_value=None), \
                patch("cbb_model_history.reconcile_market_results"):
            return record_cbb_history(pd.DataFrame([row or self.row]), "2026-11-14", "market", "baseline")

    def test_both_tracks_use_same_quote_and_frozen_forecasts_no_challenger_total(self):
        self.record()
        before = self.saved()
        final = {**self.row, "Status": "Final", "Home Score": 24, "Away Score": 21,
                 "Challenger Model Margin": 50, "Challenger Predicted Winner": "Home"}
        self.record(final, "2026-11-15T04:00Z")
        after = self.saved()
        self.assertEqual(after["challenger_model_margin"], -7)
        self.assertEqual(after["challenger_calculation"], before["challenger_calculation"])
        self.assertEqual(after["side_result"], "Correct")
        self.assertEqual(after["challenger_side_result"], "Missed")
        self.assertEqual(after["challenger_margin_error"], 10)
        report = pd.DataFrame(market_report(fetch_rows(self.connection, "SELECT * FROM market_forward_snapshots")))
        self.assertEqual(set(report[report["Model Track"].eq("Challenger")].Market), {"Spread"})
        self.assertEqual(report["Captured At"].nunique(), 1)
        self.assertFalse(paired_market_summary(report).empty)
        details = cbb_report_details([after])
        self.assertEqual(set(details["Model Track"]), {"Baseline", "Challenger"})
        self.assertEqual(len(details[details["Model Track"].eq("Challenger")]), 1)

    def test_existing_baseline_can_gain_challenger_only_before_kickoff(self):
        baseline = {k: v for k, v in self.row.items() if not k.startswith("Challenger")}
        self.record(baseline)
        before = self.saved()
        self.record(now="2026-11-14T14:00:00Z")
        after = self.saved()
        self.assertEqual(before["created_at"], after["created_at"])
        self.assertEqual(before["model_margin"], after["model_margin"])
        self.assertEqual(after["challenger_created_at"], "2026-11-14T14:00:00Z")

    def test_no_challenger_backfill_when_status_lags_past_kickoff(self):
        self.record(now="2026-11-15T04:00:00Z")
        self.assertIsNone(self.saved()["challenger_model_version"])
        self.assertEqual(self.connection.execute("SELECT COUNT(*) FROM market_forward_snapshots").fetchone()[0], 0)

    def test_reconciliation_repairs_legacy_grades_without_replacing_forecasts(self):
        self.record()
        self.connection.execute("""UPDATE cbb_model_history SET status='Final', home_score=24,
            away_score=21, side_result='Missed', scoring_result='No Signal', locked_at='original'""")
        before = self.saved()
        with patch("cbb_model_history.fetch_completed_scores") as fetch:
            counts = reconcile_cbb_results(self.connection, "2026-11-16T10:00Z")
        fetch.assert_not_called()
        after = self.saved()
        self.assertEqual(counts["grades_repaired"], 1)
        for key in ("model_margin", "projected_total", "league_total_baseline", "created_at", "locked_at", "challenger_calculation"):
            self.assertEqual(before[key], after[key])
        self.assertEqual(after["side_result"], "Correct")
        self.assertEqual(after["scoring_result"], "Missed")

    def test_final_market_scores_reconcile_model_without_fetch_or_new_quotes(self):
        self.record()
        self.connection.execute("UPDATE market_forward_snapshots SET status='Final', home_score=24, away_score=21")
        quote = self.connection.execute("SELECT market_context FROM market_forward_snapshots").fetchone()[0]
        with patch("cbb_model_history.fetch_completed_scores") as fetch:
            counts = reconcile_cbb_results(self.connection, "2026-11-16T10:00Z")
        fetch.assert_not_called()
        self.assertEqual(counts["finals_reconciled"], 1)
        self.assertEqual(self.saved()["side_result"], "Correct")
        self.assertEqual(self.connection.execute("SELECT market_context FROM market_forward_snapshots").fetchone()[0], quote)

    def test_summary_fetch_grades_missing_results_and_failures_remain_unresolved(self):
        self.record()
        with patch("cbb_model_history.fetch_completed_scores", return_value=None):
            counts = reconcile_cbb_results(self.connection, "2026-11-16T10:00Z")
        self.assertEqual(counts["unresolved"], 1)
        with patch("cbb_model_history.fetch_completed_scores", return_value={"home": 24, "away": 21}):
            counts = reconcile_cbb_results(self.connection, "2026-11-16T10:00Z")
        self.assertEqual(counts["finals_reconciled"], 1)
        self.assertEqual(self.saved()["status"], "Final")


if __name__ == "__main__":
    unittest.main()
