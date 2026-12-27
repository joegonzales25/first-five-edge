"""Exercise the UI status merge without starting the Streamlit application."""

import ast
from pathlib import Path
import unittest

import pandas as pd


tree = ast.parse(Path(__file__).with_name("app.py").read_text(encoding="utf-8-sig"))
function = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                and node.name == "nfl_card_status")
namespace = {"pd": pd}
exec(compile(ast.Module(body=[function], type_ignores=[]), "app.py", "exec"), namespace)
card_status = namespace["nfl_card_status"]
sort_function = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                     and node.name == "sort_nfl_game_cards")
exec(compile(ast.Module(body=[sort_function], type_ignores=[]), "app.py", "exec"), namespace)
sort_cards = namespace["sort_nfl_game_cards"]


class NflCardStatusTests(unittest.TestCase):
    def test_cbb_current_sorts_after_filters_before_rendering(self):
        render = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                      and node.name == "render_cbb_current")
        calls = {name: [node.lineno for node in ast.walk(render)
                        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                        and node.func.id == name]
                 for name in ("sort_nfl_game_cards", "filter_cfb_team_scope", "render_wnba_card")}
        self.assertLess(max(calls["filter_cfb_team_scope"]), min(calls["sort_nfl_game_cards"]))
        self.assertLess(max(calls["sort_nfl_game_cards"]), min(calls["render_wnba_card"]))

    def test_cbb_mixed_tipoff_formats_keep_chronological_order(self):
        games = pd.DataFrame([
            {"Game": "Late", "Status": "Scheduled", "Sort Date": "2026-12-02T03:00:00Z"},
            {"Game": "Early", "Status": "Scheduled", "Sort Date": "2026-12-01T23:00Z"},
            {"Game": "Middle", "Status": "Scheduled", "Sort Date": "2026-12-02T00:00:00+00:00"},
            {"Game": "Stale", "Status": "Scheduled", "Sort Date": "2026-12-01T19:00Z"},
            {"Game": "Finished", "Status": "Final/OT", "Sort Date": "2026-12-01T18:00:00Z"},
        ])
        ordered = sort_cards(games, now="2026-12-01T22:00Z")
        self.assertEqual(ordered.Game.tolist(), ["Early", "Middle", "Late", "Stale", "Finished"])
        self.assertTrue(ordered["Sort Date"].notna().all())

    def test_cbb_live_period_labels_move_below_upcoming_even_without_tipoff(self):
        games = pd.DataFrame([
            {"Game": "Period", "Status": "End of Period", "Sort Date": None},
            {"Game": "Second half", "Status": "2nd Half", "Sort Date": None},
            {"Game": "Overtime", "Status": "Overtime", "Sort Date": None},
            {"Game": "Upcoming", "Status": "Scheduled", "Sort Date": "2026-12-02T00:00Z"},
            {"Game": "Finished", "Status": "Final", "Sort Date": None},
        ])
        ordered = sort_cards(games, now="2026-12-01T22:00Z")
        self.assertEqual(ordered.Game.iloc[0], "Upcoming")
        self.assertEqual(ordered.Game.iloc[-1], "Finished")
        self.assertEqual(ordered["Status Sort"].tolist(), [0, 1, 1, 1, 2])

    def test_nba_current_uses_shared_sort_before_rendering(self):
        render = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                      and node.name == "render_nba_current")
        sorting = next(node for node in render.body if isinstance(node, ast.Assign)
                       and isinstance(node.value, ast.Call)
                       and isinstance(node.value.func, ast.Name)
                       and node.value.func.id == "sort_nfl_game_cards")
        cards = next(node for node in render.body if isinstance(node, ast.For)
                     and any(isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                             and call.func.id == "render_wnba_card" for call in ast.walk(node)))
        self.assertLess(sorting.lineno, cards.lineno)
        self.assertEqual(ast.unparse(sorting), "filtered = sort_nfl_game_cards(filtered)")

    def test_nba_tipoff_order_groups_upcoming_live_and_finished(self):
        games = pd.DataFrame([
            {"Game": "LAL @ BOS", "Status": "Final", "Sort Date": "2026-11-22T18:00Z"},
            {"Game": "CHI @ NY", "Status": "Halftime", "Sort Date": "2026-11-22T20:00Z"},
            {"Game": "DEN @ SAC", "Status": "Scheduled", "Sort Date": "2026-11-23T03:00Z"},
            {"Game": "MIA @ ORL", "Status": "Scheduled", "Sort Date": "2026-11-23T00:00Z"},
            {"Game": "ATL @ CLE", "Status": "Scheduled", "Sort Date": "2026-11-22T21:00Z"},
        ])
        self.assertEqual(sort_cards(games, now="2026-11-22T22:00Z").Game.tolist(),
                         ["MIA @ ORL", "DEN @ SAC", "CHI @ NY", "ATL @ CLE", "LAL @ BOS"])

    def test_upcoming_before_live_and_stale_scheduled_games(self):
        games = pd.DataFrame([
            {"Game": "Final", "Status": "Final", "Sort Date": "2026-09-24T17:00Z"},
            {"Game": "Stale scheduled", "Status": "Scheduled", "Sort Date": "2026-09-27T17:00Z"},
            {"Game": "Live", "Status": "In Progress", "Sort Date": "2026-09-27T17:00Z"},
            {"Game": "Late", "Status": "Scheduled", "Sort Date": "2026-09-28T00:20Z"},
            {"Game": "Next", "Status": "Scheduled", "Sort Date": "2026-09-27T20:05Z"},
            {"Game": "TBD", "Status": "Scheduled", "Sort Date": None},
        ])
        result = sort_cards(games, now="2026-09-27T18:00Z")
        self.assertEqual(result.Game.tolist(), ["Next", "Late", "TBD", "Live", "Stale scheduled", "Final"])
        self.assertEqual(result.loc[result.Game == "Stale scheduled", "Status"].iloc[0], "Scheduled")
        self.assertNotIn("Status Sort", games.columns)

    def test_halftime_and_exact_kickoff_move_below_upcoming(self):
        games = pd.DataFrame([
            {"Game": "Halftime", "Status": "Halftime", "Sort Date": None},
            {"Game": "Kickoff", "Status": "Pre-Game", "Sort Date": "2026-09-27T17:00Z"},
            {"Game": "Upcoming", "Status": "Scheduled", "Sort Date": "2026-09-27T20:00Z"},
        ])
        self.assertEqual(sort_cards(games, "2026-09-27T17:00Z").Game.tolist(),
                         ["Upcoming", "Kickoff", "Halftime"])

    def test_newer_snapshot_overrides_old_schedule(self):
        for status in ("In Progress", "Final", "Delayed"):
            self.assertEqual(card_status(
                {"status": "Scheduled", "updated_at": "2026-09-19T12:00:00Z"},
                {"Status": status, "Snapshot Updated At": "2026-09-20T18:00:00Z"},
            ), status)

    def test_newer_schedule_wins(self):
        self.assertEqual(card_status(
            {"status": "Scheduled", "updated_at": "2026-09-20T19:00:00Z"},
            {"Status": "In Progress", "Snapshot Updated At": "2026-09-20T18:00:00Z"},
        ), "In Progress")
        self.assertEqual(card_status(
            {"status": "Postponed", "updated_at": "2026-09-20T19:00:00Z"},
            {"Status": "Scheduled", "Snapshot Updated At": "2026-09-20T18:00:00Z"},
        ), "Postponed")

    def test_missing_times_and_statuses(self):
        self.assertEqual(card_status({"status": "Scheduled"}, {"Status": "Final"}), "Final")
        self.assertEqual(card_status({}, {}), "Scheduled")
        self.assertEqual(card_status({"status": "Scheduled"}, {}), "Scheduled")


if __name__ == "__main__":
    unittest.main()
