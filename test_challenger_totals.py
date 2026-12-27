from copy import deepcopy
from datetime import date
from datetime import datetime, timezone
from contextlib import ExitStack, nullcontext
import importlib
import json
import sqlite3
import unittest
from unittest.mock import patch

import pandas as pd

from challenger_totals import (VERSION, SETTINGS, attach_total_challenger, history_before,
                               load_total_records, record_total_predictions, total_market_record, totals_evaluation)
from cfb_market import decode_context
from market_forward import load_market_snapshots, market_report
from game_card_comparison import render_comparison_table
import nfl_maturity


def games():
    result = []
    teams = ["A", "B", "C", "D"]
    for i in range(24):
        away, home = teams[i % 4], teams[(i % 4 + 1 + (i // 4) % 3) % 4]
        result.append({"game_id": str(i), "game_date_dt": pd.Timestamp("2026-10-01T22:00Z") + pd.Timedelta(days=i),
                       "season": 2026, "away_team": away, "home_team": home, "completed": True,
                       "away_score": 70 + i % 7, "home_score": 74 + i % 5})
    return pd.DataFrame(result)


def slate():
    return pd.DataFrame([{"Game ID": "future", "Game": "A @ B", "Away": "A", "Home": "B", "Season": 2026,
        "Status": "Scheduled", "Sort Date": pd.Timestamp("2026-11-01T20:00Z"),
        "Scheduled Kickoff": "2026-11-01T20:00Z", "Model Margin": 3, "Projected Total": 145}])


class TotalModelTests(unittest.TestCase):
    def test_nfl_minimum_and_regular_season_only(self):
        for count, grade in ((3, None), (4, "D"), (12, "C")):
            history = games().assign(game_type="POST")
            history.loc[:count - 1, "game_type"] = "REG"
            result = attach_total_challenger(slate(), history, "NFL").iloc[0]
            self.assertEqual(json.loads(result["Challenger Total Calculation"]).get("maturity"), grade)
            self.assertEqual(pd.isna(result["Challenger Total Projection"]), grade is None)

    def test_all_five_sports_have_independent_total_projection_and_no_grade(self):
        for sport in SETTINGS:
            with self.subTest(sport=sport):
                result = attach_total_challenger(slate(), games(), sport).iloc[0]
                self.assertEqual(result["Challenger Total Status"], "Tracked")
                self.assertGreater(result["Challenger Total Projection"], 0)
                self.assertEqual(result["Challenger Total Version"], nfl_maturity.TOTAL_VERSION if sport == "NFL" else VERSION)
                self.assertEqual(result["Model Margin"], 3)
                self.assertEqual(result["Projected Total"], 145)
                calculation = json.loads(result["Challenger Total Calculation"])
                self.assertEqual(calculation["confidence"], "Uncalibrated")

    def test_market_baseline_and_diagnostic_challenger_totals_cannot_change_forecast(self):
        original = attach_total_challenger(slate(), games(), "CBB").iloc[0]
        changed = slate().assign(**{"Projected Total": 999, "Market Line": 400,
                                    "Challenger Projected Total": 500, "Model Margin": -80})
        second = attach_total_challenger(changed, games(), "CBB").iloc[0]
        self.assertEqual(original["Challenger Total Projection"], second["Challenger Total Projection"])

    def test_same_day_future_and_incomplete_results_are_excluded(self):
        history = games()
        original = attach_total_challenger(slate(), history, "NBA").iloc[0]
        for when, completed in (("2026-11-01T12:00Z", True), ("2026-11-02T12:00Z", True),
                                ("2026-10-30T12:00Z", False)):
            extra = {**history.iloc[0].to_dict(), "game_id": "leak", "game_date_dt": pd.Timestamp(when),
                     "completed": completed, "away_score": 900, "home_score": 900}
            combined = pd.concat([history, pd.DataFrame([extra])], ignore_index=True)
            self.assertEqual(original["Challenger Total Projection"],
                             attach_total_challenger(slate(), combined, "NBA").iloc[0]["Challenger Total Projection"])

    def test_nfl_date_only_history_does_not_shift_to_previous_day(self):
        history = games().rename(columns={"game_date_dt": "gameday_dt"}).drop(columns="completed")
        history["gameday_dt"] = history["gameday_dt"].dt.tz_localize(None).dt.normalize()
        history["game_type"] = "REG"
        extra = {**history.iloc[0].to_dict(), "game_id": "same-day", "gameday_dt": pd.Timestamp("2026-11-01"),
                 "away_score": 999, "home_score": 999}
        selected = history_before(pd.concat([history, pd.DataFrame([extra])]), date(2026, 11, 1), 2026)
        self.assertNotIn("same-day", selected.game_id.tolist())

    def test_duplicate_bad_scores_other_seasons_and_sparse_history(self):
        history = games()
        expected = attach_total_challenger(slate(), history, "WNBA").iloc[0]["Challenger Total Projection"]
        invalid = history.iloc[:1].copy().assign(game_id="bad", away_score=-1)
        other = history.copy().assign(season=2025, away_score=300)
        combined = pd.concat([history, history, invalid, other])
        self.assertEqual(expected, attach_total_challenger(slate(), combined, "WNBA").iloc[0]["Challenger Total Projection"])
        sparse = attach_total_challenger(slate(), history.iloc[:2], "WNBA").iloc[0]
        self.assertIsNone(sparse["Challenger Total Projection"])
        self.assertEqual(sparse["Challenger Total Status"], "Insufficient history")

    def test_missing_season_or_lack_of_opponent_diversity_stays_unavailable(self):
        missing = slate().drop(columns="Season")
        self.assertIsNone(attach_total_challenger(missing, games(), "NBA").iloc[0]["Challenger Total Projection"])
        repeated = games().assign(away_team="A", home_team="B")
        self.assertIsNone(attach_total_challenger(slate(), repeated, "NBA").iloc[0]["Challenger Total Projection"])


class TotalStorageTests(unittest.TestCase):
    def test_cfb_freezes_spread_separately_from_total_and_grades_both(self):
        from cfb_challenger import VERSION as spread_version
        from challenger_totals import box_side
        side = {"spread_version": spread_version, "winner": "B", "margin": 2, "maturity": "B"}
        self.prediction["Challenger Total Calculation"] = json.dumps({"spread": side})
        self.record("CFB")
        self.prediction["Challenger Total Calculation"] = json.dumps({"spread": dict(side, margin=10)})
        self.record("CFB", now="2026-11-01T17:00Z")
        self.record("CFB", {**self.prediction, "Status": "Final", "Away Score": 74, "Home Score": 75},
                    now="2026-11-02T01:00Z")
        stored, = load_total_records(self.connection, "CFB")
        self.assertEqual(box_side(stored)["challenger_model_margin"], 2)
        self.assertFalse(box_side(dict(stored, calculation="{}")))
        records = [dict(r) for r in self.connection.execute("SELECT * FROM market_forward_snapshots")]
        self.assertEqual({r["track_version"] for r in records}, {VERSION, spread_version})
        results = market_report(records)
        self.assertEqual(sorted((r["Market"], r["Result"]) for r in results),
                         [("Spread", "Cover"), ("Total", "Cover")])
        contexts = {("Challenger Total" if r["track_version"] == VERSION else "Challenger"):
                    decode_context(r["market_context"]) for r in records}
        html = render_comparison_table(self.prediction, "CFB", contexts)
        self.assertIn("-2<br>(B)", html)
        self.assertIn("148", html)

    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        self.prediction = slate().iloc[0].to_dict()
        self.prediction.update({"Challenger Total Version": VERSION, "Challenger Total Status": "Tracked",
                                "Challenger Total Projection": 148, "Challenger Total Calculation": "{}",
                                "Market Context": json.dumps({"captured_at": "2026-11-01T16:00Z", "event_id": "future",
                                 "quotes": [{"book": "DraftKings", "home_spread": -3, "total": 145, "over_odds": -110}]})})

    def tearDown(self):
        self.connection.close()

    def record(self, sport="NBA", row=None, now="2026-11-01T16:00Z"):
        with patch("market_forward.fetch_completed_scores", return_value=None):
            record_total_predictions(self.connection, sport, pd.DataFrame([row or self.prediction]),
                                     "2026-11-01", "market", "baseline", now)

    def test_nfl_upgrade_preserves_existing_total(self):
        self.record("NFL")
        self.record("NFL", {**self.prediction, "Challenger Total Version": nfl_maturity.TOTAL_VERSION,
                            "Challenger Total Projection": 200}, now="2026-11-01T17:00Z")
        records = load_total_records(self.connection, "NFL")
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["projected_total"], self.prediction["Challenger Total Projection"])

    def test_frozen_version_and_quote_settle_without_replacing_spread(self):
        self.record()
        self.record(row={**self.prediction, "Challenger Total Projection": 200}, now="2026-11-01T17:00Z")
        stored = load_total_records(self.connection, "NBA")[0]
        self.assertEqual(stored["projected_total"], 148)
        rows = self.connection.execute("SELECT * FROM market_forward_snapshots").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["track_version"], VERSION)
        self.assertIsNone(decode_context(rows[0]["market_context"])["model_margin"])
        final = {**self.prediction, "Status": "Final", "Away Score": 80, "Home Score": 70}
        self.record(row=final, now="2026-11-02T01:00Z")
        report = market_report([dict(r) for r in self.connection.execute("SELECT * FROM market_forward_snapshots")])
        self.assertEqual(report[0]["Market"], "Total")
        self.assertEqual(report[0]["Result"], "Cover")
        self.assertEqual(report[0]["Total Error"], 2)
        self.record(now="2026-11-01T17:00Z")
        self.assertEqual(load_total_records(self.connection, "NBA")[0]["status"], "Final")

    def test_no_postgame_backfill_and_all_sports_can_store(self):
        self.record(row={**self.prediction, "Status": "Final"}, now="2026-11-02T01:00Z")
        self.assertEqual(load_total_records(self.connection, "NBA"), [])
        for sport in SETTINGS:
            self.record(sport)
            self.assertEqual(len(load_total_records(self.connection, sport)), 1)

    def test_locked_upstream_game_cannot_create_new_forecast(self):
        self.record(row={**self.prediction, "Snapshot Status": "Locked"})
        self.assertEqual(load_total_records(self.connection, "NBA"), [])

    def test_each_history_writer_persists_totals_without_changing_baseline(self):
        now = datetime(2026, 11, 1, 16, tzinfo=timezone.utc)
        for sport in SETTINGS:
            with self.subTest(sport=sport):
                connection = sqlite3.connect(":memory:")
                connection.row_factory = sqlite3.Row
                module = importlib.import_module(f"{sport.lower()}_model_history")
                try:
                    with ExitStack() as patches:
                        patches.enter_context(patch.object(module, "connect", return_value=nullcontext(connection)))
                        patches.enter_context(patch("market_forward.fetch_completed_scores", return_value=None))
                        if sport == "CFB":
                            clock = patches.enter_context(patch.object(module, "datetime", wraps=datetime))
                            clock.now.return_value = now
                        elif sport != "NFL":
                            patches.enter_context(patch.object(module, "utc_now", return_value=now.isoformat()))
                        record = getattr(module, f"record_{sport.lower()}_history")
                        frame = pd.DataFrame([self.prediction])
                        if sport == "NFL":
                            record(frame, "market", "baseline", now=now)
                        else:
                            record(frame, "2026-11-01", "market", "baseline")
                    self.assertEqual(load_total_records(connection, sport)[0]["projected_total"], 148)
                    baseline = connection.execute(f"SELECT projected_total FROM {sport.lower()}_model_history").fetchone()[0]
                    self.assertEqual(baseline, 145)
                finally:
                    connection.close()

    def test_model_without_quote_stays_available_but_ungraded(self):
        self.record(row={**self.prediction, "Market Context": None})
        prediction = load_total_records(self.connection, "NBA")[0]
        record = total_market_record(prediction)
        html = render_comparison_table(self.prediction, "NBA", {"Challenger Total": decode_context(record["market_context"])})
        self.assertIn(">148</td>", html)
        self.assertNotIn("data-result", html)
        self.assertEqual(market_report([record]), [])

    def test_public_loader_deduplicates_frozen_forecast_and_priced_record(self):
        self.record()
        with patch("nba_model_history.connect", return_value=self.connection):
            loaded = load_market_snapshots("NBA", "baseline", "market")
        self.assertEqual(len(loaded), 1)
        self.assertEqual(decode_context(loaded[0]["market_context"])["component"], "total")

    def test_unpriced_forecasts_settle_without_backfilling_a_market(self):
        row = {**self.prediction, "Game ID": "12345", "Market Context": None}
        self.record(row=row)
        with patch("market_forward.fetch_completed_scores", return_value={"away": 80, "home": 70}) as fetch:
            record_total_predictions(self.connection, "NBA", pd.DataFrame(), None, "market", "baseline", "2026-11-02T01:00Z")
        fetch.assert_called_once_with("NBA", "12345")
        prediction = load_total_records(self.connection, "NBA")[0]
        self.assertEqual(prediction["status"], "Final")
        self.assertEqual(prediction["projected_total"], 148)
        self.assertEqual(self.connection.execute("SELECT COUNT(*) FROM market_forward_snapshots").fetchone()[0], 0)
        evaluation = totals_evaluation([total_market_record(prediction)])
        self.assertEqual(evaluation[0]["Absolute Error"], 2)
        self.assertEqual(evaluation[0]["Projection Bias"], -2)

    def test_missing_quote_predictions_are_returned_by_loader(self):
        self.record(row={**self.prediction, "Market Context": None})
        with patch("nba_model_history.connect", return_value=self.connection):
            loaded = load_market_snapshots("NBA", "baseline", "market")
        self.assertEqual(len(loaded), 1)
        self.assertEqual(decode_context(loaded[0]["market_context"])["projected_total"], 148)
        self.assertEqual(market_report(loaded), [])

    def test_spread_and_total_contexts_remain_independent(self):
        self.record()
        saved = dict(self.connection.execute("SELECT * FROM market_forward_snapshots").fetchone())
        context = decode_context(saved["market_context"])
        context["_snapshot"] = {"snapshot_status": "Locked", "scheduled_kickoff": self.prediction["Scheduled Kickoff"]}
        html = render_comparison_table({**self.prediction, "Status": "Final", "Away Score": 80, "Home Score": 70},
                                      "WNBA", {"Challenger Total": context})
        self.assertIn("Total at least 148 &middot; Win", html)
        self.assertNotIn("<br>-148", html)


if __name__ == "__main__":
    unittest.main()
