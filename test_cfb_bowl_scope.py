import ast
from datetime import date
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

from cfb_agent import build_current_slate
from cfb_data import cfb_game_scope, normalize_cfbd_games, scope_matches
from cfb_model_history import repair_cfb_scopes
from cfb_model_history import init_db, prediction_values, MARKETS, insert_prediction
from performance_reporting import cfb_report_details
from cfb_market import forward_rows
from test_cfb_agent import current_game, prior_games


class CFBBowlScopeTests(unittest.TestCase):
    def test_scope_distinguishes_bowls_cfp_regular_and_legacy(self):
        for notes, expected in [("Cure Bowl", "Bowl"), ("", "Unknown"),
                                ("College Football Playoff First Round", "CFP First Round"),
                                ("Rose Bowl - CFP Quarterfinal", "CFP Quarterfinal"),
                                ("CFP Semi-final", "CFP Semifinal"),
                                ("CFP National Championship", "CFP National Championship")]:
            self.assertEqual(cfb_game_scope({"season_type": "postseason", "notes": notes}), expected)
            self.assertEqual(scope_matches(expected, "CFP"), expected.startswith("CFP"))
        self.assertEqual(cfb_game_scope({"season_type": "regular", "notes": "SEC Championship"}), "Conference Championship")
        self.assertEqual(cfb_game_scope({"season_type": "regular"}), "Regular Season")
        self.assertEqual(cfb_game_scope({}), "Unknown")

    def test_cfbd_bowl_is_included(self):
        rows = [{"id": 1, "season": 2026, "season_type": "postseason",
                 "start_date": "2026-12-22T18:30Z", "away_team": "Alpha",
                 "home_team": "Beta", "away_classification": "fbs",
                 "home_classification": "fbs", "notes": "Cure Bowl"}]
        self.assertEqual(len(normalize_cfbd_games(rows, {"alpha", "beta"})), 1)

    def test_bowl_warning_and_scope_survive_storage_and_reports(self):
        game = current_game()
        game["season_type"] = "postseason"
        game["notes"] = "Cure Bowl"
        with patch("cfb_agent.load_cfb_season", return_value=game), \
                patch("cfb_agent.load_cfb_prior_season", return_value=prior_games()):
            slate, _ = build_current_slate(season=2026, slate_date=date(2026, 8, 29))
        row = slate.iloc[0].to_dict()
        self.assertEqual(row["Game Scope"], "Bowl")
        self.assertTrue(any("Bowl roster" in reason for reason in row["Downgrade Reasons"]))
        values = prediction_values(row, "Full Game", MARKETS["Full Game"],
                                   "2026-08-29", "market", "model", "2026-08-29T12:00Z")
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        try:
            init_db(connection)
            insert_prediction(connection, values)
            saved = dict(connection.execute("SELECT * FROM cfb_model_history").fetchone())
            self.assertEqual(saved["game_scope"], "Bowl")
            connection.execute("UPDATE cfb_model_history SET snapshot_status='Locked'")
            game["notes"] = "CFP Quarterfinal - Rose Bowl"
            self.assertEqual(repair_cfb_scopes(connection, game.assign(home_team="Another")), 0)
            self.assertEqual(repair_cfb_scopes(connection, game), 1)
            self.assertEqual(repair_cfb_scopes(connection, game), 0)
            updated = dict(connection.execute("SELECT * FROM cfb_model_history").fetchone())
            self.assertEqual(updated, dict(saved, game_scope="CFP Quarterfinal", snapshot_status="Locked"))
            self.assertIn("Bowl roster", saved["downgrade_reasons"])
            saved.update(snapshot_status="Locked", decision_tier="Watch")
            self.assertEqual(cfb_report_details([saved]).iloc[0]["Game Scope"], "Bowl")
            with patch("cfb_market.valid_context", return_value={}), \
                    patch("cfb_market.comparison_rows", return_value=[{"Market": "Spread"}]):
                self.assertEqual(forward_rows([saved])[0]["Game Scope"], "Bowl")
            saved.pop("game_scope")
            self.assertEqual(cfb_report_details([saved]).iloc[0]["Game Scope"], "Unknown")
        finally:
            connection.close()

    def test_bowl_card_displays_specific_warning_without_affecting_other_sports(self):
        tree = ast.parse(Path("app.py").read_text(encoding="utf-8-sig"))
        function = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                        and n.name == "cfb_availability_notice")
        namespace = {}
        exec(ast.unparse(function), namespace)
        notice = namespace["cfb_availability_notice"]
        self.assertIn("opt-outs", notice({"Sport": "CFB", "Game Scope": "Bowl"}))
        self.assertEqual(notice({"Sport": "NFL", "Game Scope": "Bowl"}), "")


if __name__ == "__main__":
    unittest.main()
