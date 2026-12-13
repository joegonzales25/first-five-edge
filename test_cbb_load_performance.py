import ast
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import Mock, patch

import streamlit as st

from cbb_model_history import (
    init_db, insert_prediction, load_cbb_history, load_cbb_performance_summary,
    load_cbb_performance_tables, prediction_values,
)
from cbb_performance import cbb_load_stage


class CbbLoadPerformanceTests(unittest.TestCase):
    def test_date_scoped_history_query_preserves_release_filters(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        try:
            init_db(connection)
            for game_id, day, version in [("1", "2026-12-12", "v"),
                                           ("2", "2026-12-11", "v"),
                                           ("3", "2026-12-12", "other")]:
                insert_prediction(connection, prediction_values(
                    {"Game ID": game_id, "Game": "A @ H", "Status": "Scheduled"},
                    day, "m", version, "2026-12-12T12:00Z"))
            with patch("cbb_model_history.connect", return_value=connection):
                selected = load_cbb_history("v", "m", slate_date="2026-12-12")
                all_dates = load_cbb_history("v", "m")
            self.assertEqual([r["game_id"] for r in selected], ["1"])
            self.assertEqual({r["game_id"] for r in all_dates}, {"1", "2"})
            indexes = connection.execute("PRAGMA index_list(cbb_model_history)").fetchall()
            self.assertIn("cbb_history_slate_release", [r["name"] for r in indexes])
        finally:
            connection.close()

    def test_supplied_rows_skip_database_reads_including_empty_history(self):
        with patch("cbb_model_history.load_cbb_history", side_effect=AssertionError("unexpected read")):
            self.assertEqual(load_cbb_performance_summary(rows=[])["snapshots"], 0)
            self.assertEqual(load_cbb_performance_tables(rows=[])["core"], [])

    def test_cached_sidebar_reports_and_slate_share_reads(self):
        tree = ast.parse(Path("app.py").read_text(encoding="utf-8-sig"))
        names = {"load_cbb_history", "load_cbb_performance_summary", "load_cbb_performance_tables"}
        functions = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
        read = Mock(return_value=[{"game_id": "1", "slate_date": "2026-12-12"}])
        summary = Mock(return_value={"snapshots": 1})
        tables = Mock(return_value={"core": []})
        namespace = {"st": st, "cbb_load_stage": cbb_load_stage, "read_cbb_history": read,
                     "read_cbb_performance_summary": summary, "read_cbb_performance_tables": tables}
        exec(compile(ast.Module(body=functions, type_ignores=[]), "app.py", "exec"), namespace)
        for name in names:
            namespace[name].clear()
        namespace["load_cbb_performance_summary"](model_version="v", market_version="m")
        namespace["load_cbb_history"](model_version="v", market_version="m")
        namespace["load_cbb_performance_tables"](model_version="v", market_version="m")
        self.assertEqual(read.call_count, 1)
        for _ in range(2):
            namespace["load_cbb_history"]("v", "m", "2026-12-12")
        self.assertEqual(read.call_count, 2)
        self.assertEqual(read.call_args.kwargs["slate_date"], "2026-12-12")
        summary.assert_called_once_with(rows=read.return_value)
        tables.assert_called_once_with(rows=read.return_value)
        for name in names:
            namespace[name].clear()

    def test_load_timing_logs_even_when_stage_fails(self):
        with self.assertLogs("first_five_edge.cbb", level="INFO") as logs:
            with self.assertRaises(ValueError):
                with cbb_load_stage("test"):
                    raise ValueError("offline")
        self.assertIn("stage=test elapsed_ms=", logs.output[0])


if __name__ == "__main__":
    unittest.main()
