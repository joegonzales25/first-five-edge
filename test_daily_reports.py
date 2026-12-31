from contextlib import closing
from datetime import date
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

import pandas as pd

import daily_reports as reports
import cfb_market


NOW = "2026-12-28T14:00:00+00:00"


def saved(**changes):
    return {"game_id": "1", "game": "A @ H", "away_team": "A", "home_team": "H",
            "slate_date": "2026-12-27", "season": 2026, "snapshot_status": "Locked",
            "model_version": "baseline", "market_version": "release", "created_at": "2026-12-27T12:00:00Z",
            "status": "Final", "home_score": 21, "away_score": 19, "predicted_winner": "H",
            "model_margin": 4, "projected_total": 47, "side_result": "Correct",
            "scoring_result": "Missed", **changes}


def record(**changes):
    row = {**reports.base_row("NFL", saved()), "Market": "Spread", "Evaluation Basis": "Market comparison",
           "Book": "DraftKings", "Market Line": -3.5, "Comparison": "H -3.5", "Result": "Miss",
           "Hypothetical Units": -1, "American Odds": -110, "Captured At": "2026-12-27T12:00:00Z",
           "Rule": "projection-direction-v1", "Projection Error": 2, "Projection Bias": 2, **changes}
    row["Record ID"] = reports.identity(row)
    return row


def frame(rows):
    return pd.DataFrame(rows).reindex(columns=reports.FIELDS)


class ReportTests(unittest.TestCase):
    def test_cfb_rounds_and_bowls_stay_separate(self):
        from cfb_data import apply_history_scopes
        quote = {"game_id": "1", "market_context": '{"game_scope":"Bowl"}'}
        apply_history_scopes([quote], [saved(game_scope="CFP Quarterfinal")])
        self.assertEqual(quote["game_scope"], "CFP Quarterfinal")
        self.assertEqual(quote["market_context"], '{"game_scope":"Bowl"}')
        rows = [record(**{"Sport": "CFB", "Game Scope": scope}) for scope in
                ("CFP First Round", quote["game_scope"], "Bowl")]
        summary = reports.summary(frame(rows))
        self.assertEqual(set(summary["CFB Scope"]), {"CFP First Round", "CFP Quarterfinal", "Bowl"})
        self.assertEqual(summary["Rows"].sum(), 3)

    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        reports.init_report_db(self.connection)

    def tearDown(self):
        self.connection.close()

    def test_only_locked_forecasts_enter_results(self):
        for state in ("Pregame", "Not Tracked", None):
            self.assertEqual(reports.model_rows("NBA", saved(snapshot_status=state)), [])
            self.assertEqual(reports.market_rows("NBA", saved(snapshot_status=state)), [])

    def test_models_and_market_grading_are_distinct(self):
        rows = reports.model_rows("NFL", saved())
        self.assertEqual(rows[0]["Result"], "Correct")
        self.assertEqual(rows[0]["Evaluation Basis"], "Outright winner")
        self.assertEqual(rows[0]["Projection Bias"], 2)
        self.assertEqual(rows[1]["Projection Bias"], 7)
        context = {"model_margin": 4, "projected_total": 47, "quotes": [{"book": "DraftKings", "home_spread": -3.5,
                   "total": 47.5, "home_spread_odds": -110, "away_spread_odds": -110, "under_odds": -110}]}
        comparisons = reports.market_rows("NFL", saved(track="Baseline", track_version="baseline", market_context=json.dumps(context)))
        self.assertEqual(comparisons[0]["Result"], "Miss")
        self.assertEqual(comparisons[0]["Picked Team"], "H")
        self.assertEqual(comparisons[1]["Result"], "Cover")

    def test_weekly_football_discipline_by_projected_team(self):
        analysis = json.dumps({"teams": {"H": {"discipline": {"yards": 30}},
                                         "A": {"discipline": {"yards": 50}}}})
        rows = reports.model_rows("NFL", saved(pregame_analysis=analysis, challenger_status="Tracked",
                                              challenger_model_version="2", challenger_model_margin=-2))
        rows += reports.model_rows("CFB", saved(market="Full Game", pregame_analysis=analysis))
        rows += reports.model_rows("CFB", saved(market="Scoring Environment", pregame_analysis=analysis))
        rows += reports.model_rows("NFL", saved(game_id="other", pregame_analysis="bad"))
        files = reports.build_bundle(rows, [], "2026-12-28", "Weekly", NOW)["files"]
        data = pd.read_csv(io.StringIO(files["football_penalties.csv"]))
        self.assertEqual(len(data), 6)
        self.assertEqual(data["Yards/game vs matchup"].dropna().tolist(), [20, -20, 20, -20])
        self.assertIn("1 of 2 games", files["review_nfl.md"])
        self.assertIn("fewer: 0-1", files["review_cfb.md"])
        self.assertIn("more: 0-1", files["review_nfl.md"])
        self.assertNotIn("Team Discipline", files["review_nba.md"])

    def test_mlb_uses_outcome_not_score_string(self):
        rows = reports.model_rows("MLB", saved(market="Full Game", pick="H", result="Final: A 19, H 21", outcome="Hit"))
        self.assertEqual(rows[0]["Result"], "Correct")
        self.assertEqual(rows[0]["Stored Result"], "Final: A 19, H 21")
        self.assertEqual(rows[0]["Picked Team"], "H")

    def test_discovery_uses_frozen_discovery_result(self):
        rows = reports.model_rows("NFL", saved(side_tracking_segment="Watch", side_result="No Signal", side_discovery_pick="A", side_discovery_result="Missed"))
        self.assertEqual(rows[0]["Pick"], "A")
        self.assertEqual(rows[0]["Result"], "Missed")

    def test_challenger_version_not_baseline_version(self):
        rows = reports.model_rows("CBB", saved(challenger_status="Tracked", challenger_model_version="adjusted", challenger_model_margin=1,
            challenger_predicted_winner="H", challenger_side_result="Correct"))
        self.assertEqual(rows[-1]["Model"], "adjusted")
        self.assertEqual(rows[-1]["Baseline Version"], "baseline")

    def test_summary_matches_existing_market_statistics(self):
        rows = frame([record(Result="Cover", **{"Hypothetical Units": 100/110}),
                      record(**{"Game ID": "2", "Result": "Miss"}),
                      record(**{"Game ID": "3", "Result": "Push", "Hypothetical Units": 0}),
                      record(**{"Game ID": "4", "Result": "Pending", "Hypothetical Units": None})])
        stats = reports.summary(rows).iloc[0]
        expected = reports.market_statistics(rows)
        self.assertEqual(stats["Win Rate %"], 50)
        self.assertEqual(stats["Priced Settled"], expected["Priced Settled"])
        self.assertEqual(stats["Net Units"], expected["Net Units"])
        self.assertEqual(stats["Pending"], 1)

    def test_matching_both_components_and_exact_quote_requirements(self):
        baseline = record(Result="Cover", **{"Hypothetical Units": 0.9})
        challenger = record(**{"Model Track": "Challenger", "Model": "challenger"})
        self.assertEqual(len(reports.matched_records(frame([baseline, challenger]))), 2)
        for field, value in (("Captured At", "other"), ("Market Line", -4), ("Rule", "other"), ("Result", "Pending"), ("Game ID", "other")):
            with self.subTest(field=field):
                self.assertTrue(reports.matched_records(frame([baseline, {**challenger, field: value}])).empty)
        total_base = {**baseline, "Market": "Total"}
        total_challenger = {**challenger, "Market": "Total", "Model": "totals-version"}
        self.assertEqual(len(reports.matched_records(frame([baseline, challenger, total_base, total_challenger]))), 4)
        self.assertTrue(reports.matched_records(frame([baseline, baseline, challenger])).empty)

    def test_matched_maturity_applies_to_both_tracks_without_pooling_d(self):
        rows = []
        for grade in ("B", "D"):
            base = record(**{"Sport": "NBA", "Game ID": grade})
            rows.extend([base, {**base, "Model Track": "Challenger", "Model": "box",
                                "Challenger Maturity": grade}])
        matched = reports.matched_records(frame(rows))
        self.assertEqual(matched["Challenger Maturity"].tolist(), ["B", "B", "D", "D"])
        self.assertEqual(len(reports.summary(matched)), 4)
        self.assertEqual(len(reports.summary(frame(rows))), 3)

    def test_daily_dates_new_settlements_and_no_duplicates(self):
        old = record(**{"Game ID": "old", "Slate": "2026-12-20", "Settlement Observed At": NOW})
        pending = record(**{"Game ID": "pending", "Result": "Pending"})
        today = record(**{"Game ID": "today", "Slate": "2026-12-28"})
        bundle = reports.build_bundle([old, pending, today], [], "2026-12-28", "Daily", NOW)
        rows = pd.read_csv(io.StringIO(bundle["files"]["combined.csv"]))
        self.assertEqual(set(rows["Game ID"]), {"old", "pending"})
        self.assertEqual((bundle["start"], bundle["end"]), ("2026-12-27", "2026-12-27"))

    def test_last_completed_week_on_monday_and_midweek(self):
        for day in ("2026-12-28", "2026-12-30"):
            bundle = reports.build_bundle([], [], day, "Weekly", NOW)
            self.assertEqual((bundle["start"], bundle["end"]), ("2026-12-21", "2026-12-27"))
        self.assertEqual(reports.et_date("2026-12-28T03:00:00Z"), date(2026, 12, 27))
        self.assertEqual(reports.et_date("2026-07-01T04:00:00Z"), date(2026, 7, 1))

    def test_bootstrap_pending_to_final_rerun_and_correction(self):
        old = record()
        pending = record(**{"Game ID": "late", "Result": "Pending"})
        reports.annotate_settlements(self.connection, [old, pending], "2026-12-27T14:00:00Z", True)
        self.assertIsNone(old["Settlement Observed At"])
        final = record(**{"Game ID": "late", "Result": "Cover", "Hypothetical Units": 0.9})
        reports.annotate_settlements(self.connection, [final], NOW, True)
        self.assertEqual(final["Settlement Change"], "Newly settled")
        before = self.connection.total_changes
        reports.annotate_settlements(self.connection, [final], NOW, True)
        self.assertEqual(self.connection.total_changes, before)
        self.assertEqual(final["Settlement Observed At"], NOW)
        corrected = {**final, "Result": "Miss"}
        reports.annotate_settlements(self.connection, [corrected], "2026-12-29T14:00:00Z", True)
        self.assertEqual(corrected["Settlement Change"], "Correction")
        self.assertEqual(self.connection.execute("SELECT COUNT(*) FROM monitoring_settlements").fetchone()[0], 2)

    def test_team_records_are_selected_team_only_not_totals(self):
        rows = [record(**{"Picked Team": "H"}), record(**{"Game ID": "2", "Market": "Total", "Picked Team": None})]
        bundle = reports.build_bundle(rows, [], "2026-12-28", "Daily", NOW)
        teams = pd.read_csv(io.StringIO(bundle["files"]["period_team_records.csv"]))
        self.assertEqual(teams["Picked Team"].tolist(), ["H"])
        self.assertEqual(teams["Rows"].tolist(), [1])

    def test_season_cohorts_and_versions_not_mixed(self):
        rows = [record(**{"Season": 2025, "Slate": "2025-12-01"}),
                record(**{"Season": 2026, "Model": "old"}), record(**{"Season": 2026, "Model": "new", "Game ID": "2"})]
        bundle = reports.build_bundle(rows, [], "2026-12-28", "Daily", NOW)
        season = pd.read_csv(io.StringIO(bundle["files"]["season_summary.csv"]))
        self.assertEqual(set(season["Season"]), {2026})
        self.assertEqual(set(season["Model"]), {"new", "old"})

    def test_zip_contents_and_csv_formula_protection(self):
        bundle = reports.build_bundle([record(Game="=BAD()")], [], "2026-12-28", "Daily", NOW)
        self.assertIn("'=BAD()", bundle["files"]["combined.csv"])
        with zipfile.ZipFile(io.BytesIO(reports.bundle_zip(bundle))) as archive:
            self.assertIn("combined.csv", archive.namelist())
            self.assertIn("review.md", archive.namelist())
            self.assertIn("nba.csv", archive.namelist())

    def test_backups_precede_database_writes(self):
        import generate_monitoring_reports as cli
        handle = SimpleNamespace(execute=self.connection.execute, commit=self.connection.commit, close=lambda: None)
        with tempfile.TemporaryDirectory() as folder, patch.object(sys, "argv", ["report", "--output", folder]), \
                patch("model_history.connect", return_value=handle), \
                patch.object(reports, "collect_all", return_value=([record()], [])), \
                patch.object(reports, "_save_settlements", side_effect=ValueError("SQLITE_BUSY")):
            with self.assertRaisesRegex(ValueError, "SQLITE_BUSY"):
                cli.main()
            backups = list(Path(folder).glob("*.zip"))
            self.assertEqual(len(backups), 2)
            self.assertTrue(all(zipfile.is_zipfile(path) for path in backups))
            self.assertFalse(self.connection.in_transaction)

    def test_generation_is_idempotent_and_archives_both_reports(self):
        rows = [record()]
        handle = SimpleNamespace(execute=self.connection.execute, commit=self.connection.commit, close=lambda: None)
        with patch("model_history.connect", return_value=handle), \
                patch.object(reports, "collect_all", return_value=(rows, [{"Sport": "NFL"}])), \
                patch.object(reports, "utc_now", return_value=NOW):
            reports.generate_reports()
            reports.generate_reports()
            index = reports.load_archives()
            self.assertNotIn("payload", index[0])
            archived = reports.load_archive("2026-12-28", "Daily")
            self.assertIn("combined.csv", archived["files"])
            self.assertEqual(archived["report_date"], "2026-12-28")
        self.assertEqual(self.connection.execute("SELECT COUNT(*) FROM monitoring_reports").fetchone()[0], 2)
        self.assertEqual(self.connection.execute("SELECT COUNT(*) FROM monitoring_settlements").fetchone()[0], 1)

    def test_collect_errors_are_explicit_not_empty_success(self):
        with patch.object(reports, "collect_sport", side_effect=RuntimeError("private credentials must not be exported")):
            rows, health = reports.collect_all()
        self.assertFalse(rows)
        self.assertEqual(len(health), 8)
        self.assertTrue(all(r["Read Status"] == "Unavailable (RuntimeError)" for r in health))

    def test_cfb_legacy_quote_and_shared_quote_not_counted_twice(self):
        context = {"model_margin": 4, "projected_total": 47, "captured_at": "2026-12-27T12:00:00Z",
                   "version": "projection-direction-v1", "source": "ESPN summary",
                   "quotes": [{"book": "DraftKings", "home_spread": -3.5, "home_spread_odds": -110, "away_spread_odds": -110}]}
        history = saved(market="Full Game", pick="H", result="Correct", market_context=json.dumps(context),
                        scheduled_kickoff="2026-12-27T18:00:00Z", updated_at=NOW)
        shared = {**history, "sport": "CFB", "track": "Baseline", "track_version": "baseline"}
        proxy = SimpleNamespace(close=lambda: None)
        module = SimpleNamespace(connect=lambda: proxy)
        tables = {"cfb_model_history": [history], "market_forward_snapshots": [shared], "challenger_total_predictions": []}
        with patch.object(reports.importlib, "import_module", return_value=module), \
                patch.object(reports, "read_table", side_effect=lambda connection, name, sport=None: tables[name]), \
                patch.object(cfb_market, "valid_context", return_value=context):
            rows, health = reports.collect_sport("CFB")
        self.assertEqual(len([r for r in rows if r["Evaluation Basis"] == "Market comparison"]), 1)
        self.assertEqual(health["History Rows"], 1)

    def test_unpriced_challenger_totals_still_have_error_and_no_market_grade(self):
        total = saved(sport="NBA", projected_total=42, total_version="totals", calculation="{}")
        tables = {"nba_model_history": [saved()], "market_forward_snapshots": [], "challenger_total_predictions": [total]}
        module = SimpleNamespace(connect=lambda: SimpleNamespace(close=lambda: None))
        with patch.object(reports.importlib, "import_module", return_value=module), \
                patch.object(reports, "read_table", side_effect=lambda connection, name, sport=None: tables[name]):
            rows, _ = reports.collect_sport("NBA")
        total_row = next(r for r in rows if r["Evaluation Basis"] == "Projection error")
        self.assertEqual(total_row["Result"], "Evaluated")
        self.assertEqual(total_row["Projection Error"], 2)
        self.assertNotIn("Hypothetical Units", total_row)

    def test_unknown_season_excluded_only_from_season_report(self):
        bundle = reports.build_bundle([record(Season=None)], [], "2026-12-28", "Daily", NOW)
        self.assertTrue(bundle["files"]["period_summary.csv"].strip())
        self.assertFalse(bundle["files"]["season_summary.csv"].strip())

    def test_slate_day_is_not_shifted_to_prior_et_day(self):
        self.assertEqual(reports.slate_day("2026-12-27"), date(2026, 12, 27))

    def test_ambiguous_duplicate_records_excluded(self):
        with patch.object(reports, "collect_sport", return_value=([record(), record()], {"Sport": "NFL"})):
            rows, health = reports.collect_all()
        self.assertFalse(rows)
        self.assertTrue(all(r["Duplicate Identity Warning"] for r in health))

    def test_nba_revisits_recent_slates_without_backdating_new_predictions(self):
        import snapshot_nba_slate as snapshot
        args = SimpleNamespace(date=None, timezone="America/New_York", settlement_lookback_days=3)
        with patch.object(snapshot, "slate_date_for_args", return_value=date(2026, 12, 28)):
            self.assertEqual(snapshot.slate_dates_for_args(args), [date(2026, 12, n) for n in (25, 26, 27, 28)])
            args.date = "2026-12-28"
            self.assertEqual(snapshot.slate_dates_for_args(args), [date(2026, 12, 28)])

    def test_workflow_health_is_last_and_runs_after_failures(self):
        for sport in reports.SPORTS:
            text = Path(f".github/workflows/{sport.lower()}-snapshot.yml").read_text()
            self.assertIn("if: always()", text)
            self.assertIn(f"report_snapshot_status.py --sport {sport}", text)
            self.assertGreater(text.index("Record workflow health"), text.rindex("python snapshot_"))

    def test_cli_writes_artifacts_and_preserves_source_history(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            env = {**os.environ, "HISTORY_BACKEND": "sqlite", "PYTHONDONTWRITEBYTECODE": "1"}
            env["FIRST_FIVE_EDGE_HISTORY_DB"] = str(root / "mlb.sqlite")
            for sport in reports.SPORTS[1:]:
                env[f"FIRST_FIVE_EDGE_{sport}_HISTORY_DB"] = str(root / f"{sport.lower()}.sqlite")
            source = root / "nba.sqlite"
            row = saved(slate_date=str(reports.et_date(reports.utc_now()) - pd.Timedelta(days=1)))
            with closing(sqlite3.connect(source)) as connection:
                fields = ",".join(f"{key} {'REAL' if isinstance(value, (int, float)) else 'TEXT'}" for key, value in row.items())
                connection.execute(f"CREATE TABLE nba_model_history ({fields})")
                connection.execute(f"INSERT INTO nba_model_history VALUES ({','.join('?' for _ in row)})", list(row.values()))
                connection.commit()
                before = connection.execute("SELECT * FROM nba_model_history").fetchall()
            result = subprocess.run([sys.executable, "-B", "generate_monitoring_reports.py", "--output", str(root / "artifacts")],
                                    env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            archives = list((root / "artifacts").glob("*.zip"))
            self.assertEqual(len(archives), 2)
            with zipfile.ZipFile(next(path for path in archives if path.name.startswith("daily"))) as archive:
                nba = pd.read_csv(io.BytesIO(archive.read("nba.csv")))
                self.assertEqual(len(nba), 2)
                self.assertEqual(set(nba["Evaluation Basis"]), {"Outright winner", "Internal scoring baseline"})
            with closing(sqlite3.connect(source)) as connection:
                self.assertEqual(connection.execute("SELECT * FROM nba_model_history").fetchall(), before)


if __name__ == "__main__":
    unittest.main()
