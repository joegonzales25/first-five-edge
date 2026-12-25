from contextlib import nullcontext
import json
import math
import sqlite3
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

import nba_model_history as history


NOW = "2026-12-25T23:00:00+00:00"
PREDICTION = {"Game ID": "game-one", "Season": 2027, "Game": "A @ H", "Away": "A", "Home": "H",
              "Status": "Scheduled", "Model Margin": 3, "Projected Total": 220.5,
              "Sort Date": pd.Timestamp("2026-12-25T18:00Z")}


class StrictConnection:
    """Reject bindings a local SQLite driver might silently tolerate."""

    def __init__(self, connection):
        self.connection = connection
        self.bindings = []

    def __getattr__(self, name):
        return getattr(self.connection, name)

    def execute(self, sql, params=()):
        for value in params:
            if value is not None and type(value) not in (str, int, float, bool, bytes):
                raise TypeError(f"Non-native SQL parameter: {type(value).__name__}")
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError("Non-finite SQL parameter")
        json.dumps([v for v in params if not isinstance(v, bytes)], allow_nan=False)
        self.bindings.append(list(params))
        return self.connection.execute(sql, params)


class NbaDbValueTests(unittest.TestCase):
    def setUp(self):
        self.raw = sqlite3.connect(":memory:")
        self.raw.row_factory = sqlite3.Row
        self.connection = StrictConnection(self.raw)
        history.init_db(self.connection)

    def tearDown(self):
        self.raw.close()

    def insert(self, row=None):
        values = history.prediction_values(row or PREDICTION, "2026-12-25", "market", "model", NOW)
        history.insert_prediction(self.connection, values)

    def test_missing_and_nonfinite_numbers_become_database_null(self):
        for value in (None, pd.NA, pd.NaT, float("nan"), float("inf"), -float("inf"),
                      np.float32("nan"), np.float64("inf")):
            with self.subTest(value=value):
                self.assertIsNone(history.db_value(value))
                self.assertIsNone(history.safe_float(value))
                self.assertIsNone(history.safe_int(value))
        for value in ("nan", "inf", "-inf", ""):
            self.assertIsNone(history.safe_float(value))

    def test_numpy_numbers_are_native_and_valid_values_are_preserved(self):
        values = history.db_values([np.int64(7), np.float32(1.5), np.bool_(True), "Pending", None, b"raw"])
        self.assertEqual(values, [7, 1.5, 1, "Pending", None, b"raw"])
        self.assertEqual([type(v) for v in values[:3]], [int, float, int])
        self.assertEqual(history.safe_float("12.5"), 12.5)
        self.assertEqual(history.safe_int("12"), 12)

    def test_insert_sanitizes_text_and_numeric_missing_values(self):
        self.insert({**PREDICTION, "Predicted Winner": np.nan, "Model Signal": pd.NA,
                     "Edge Score": float("inf"), "Rest Edge": -float("inf")})
        saved = dict(self.raw.execute("SELECT * FROM nba_model_history").fetchone())
        for field in ("predicted_winner", "model_signal", "edge_score", "rest_edge"):
            self.assertIsNone(saved[field])
        self.assertEqual(saved["projected_total"], 220.5)

    def test_reported_nan_actual_winner_update_binds_real_null(self):
        self.insert()
        values = history.result_values({"Status": "Scheduled", "Actual Winner": np.nan,
                                        "Side Result": pd.NA, "Scoring Result": np.nan}, NOW)
        values.update(margin_error=float("inf"), total_error=np.float64("nan"))
        history.update_result(self.connection, "game-one", "market", "model", values)
        params = self.connection.bindings[-1]
        self.assertIsNone(params[3])
        saved = dict(self.raw.execute("SELECT * FROM nba_model_history").fetchone())
        for field in ("actual_winner", "actual_total", "side_result", "scoring_result", "margin_error", "total_error"):
            self.assertIsNone(saved[field])
        self.assertEqual(saved["projected_total"], 220.5)
        self.assertEqual(saved["snapshot_status"], "Pregame")

    def test_missing_status_does_not_raise_or_lock(self):
        self.insert()
        values = history.result_values({"Status": pd.NA}, NOW)
        history.update_result(self.connection, "game-one", "market", "model", values)
        self.assertEqual(self.raw.execute("SELECT snapshot_status FROM nba_model_history").fetchone()[0], "Pregame")

    def test_mixed_final_and_pending_slate_completes_real_recording_path(self):
        self.insert()
        final = {**PREDICTION, "Status": "Final", "Away Score": 105, "Home Score": 110,
                 "Actual Total": 215, "Actual Winner": "H", "Predicted Winner": "H",
                 "Side Result": "Correct", "Scoring Result": "Missed"}
        upcoming = {**PREDICTION, "Game ID": "game-two", "Game": "B @ C", "Away": "B", "Home": "C",
                    "Status": "Scheduled", "Sort Date": pd.Timestamp("2026-12-26T03:00Z")}
        slate = pd.DataFrame([final, upcoming])
        self.assertTrue(pd.isna(slate.iloc[1]["Actual Winner"]))
        with patch.object(history, "connect", return_value=nullcontext(self.connection)), \
                patch.object(history, "utc_now", return_value=NOW):
            counts = history.record_nba_history(slate, "2026-12-25", "market", "model")
        self.assertEqual(counts, {"inserted": 1, "updated": 1, "skipped_without_snapshot": 0})
        saved = {row["game_id"]: dict(row) for row in self.raw.execute("SELECT * FROM nba_model_history")}
        self.assertEqual(saved["game-one"]["actual_winner"], "H")
        self.assertEqual(saved["game-one"]["snapshot_status"], "Locked")
        self.assertIsNone(saved["game-two"]["predicted_winner"])
        self.assertIsNone(saved["game-two"]["actual_winner"])


if __name__ == "__main__":
    unittest.main()
