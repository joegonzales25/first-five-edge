import ast
from html import escape
import re
from pathlib import Path
import unittest

from game_card_comparison import render_comparison_table, team_label


ROW = {"Game": "Iowa @ Tennessee", "Away": "Iowa", "Home": "Tennessee",
       "Model Margin": 2.29, "Projected Total": 40.5, "Confidence": "C"}
CONTEXT = {"model_margin": 2.29, "projected_total": 40.5,
           "quotes": [{"book": "DraftKings", "home_spread": -4, "total": 36.5}]}


class ComparisonTests(unittest.TestCase):
    def test_open_comparison_style_has_consistent_rows_and_striping(self):
        source = Path("app.py").read_text(encoding="utf-8-sig")
        cells = re.search(r"\.card-comparison th, \.card-comparison td\s*\{([^}]+)\}", source).group(1)
        header = re.search(r"\.card-comparison thead th\s*\{([^}]+)\}", source).group(1)
        self.assertIn("border: 0", cells)
        self.assertIn("background: transparent", cells)
        self.assertIn("padding: 11px 4px", cells)
        self.assertIn("font-size: 12px", header)
        self.assertIn("color: #94a3b8", header)
        self.assertNotIn("background:", header)
        self.assertNotIn(".card-comparison tbody tr:not(:last-child)", source)
        self.assertIn(".card-comparison tbody tr:nth-child(even) {", source)
        self.assertIn("background: rgba(255, 255, 255, 0.035)", source)
        self.assertNotIn(".card-comparison tbody tr:last-child", source)
        labels = re.search(r"\.card-comparison tbody th\s*\{([^}]+)\}", source).group(1)
        self.assertIn("font-size: 12px", labels)
        self.assertIn("color: #94a3b8", labels)

    def test_light_data_cells_keep_titles_muted_without_edge_overrides(self):
        source = Path("app.py").read_text(encoding="utf-8-sig")
        data = re.search(r"\.card-comparison tbody td\s*\{([^}]+)\}", source).group(1)
        self.assertIn("background: #263449", data)
        self.assertIn("color: #f8fafc", data)
        self.assertIn("border-radius: 4px", data)
        self.assertIn("border-spacing: 4px 6px", source)
        self.assertNotIn(".card-comparison tbody tr:last-child", source)

    def test_market_and_model_are_separate_from_winner(self):
        html = render_comparison_table(ROW, "CFB", {"Baseline": CONTEXT}, show_edge=True)
        for text in ("Projected Winner: <strong>TENN</strong>", "IOWA<br>+4", "Over<br>36.5",
                     "TENN<br>by 2.29", "Challenger", "Game</th>", "Half</th>", "Total</th>"):
            self.assertIn(text, html)
        self.assertNotIn("(C)", html)

    def test_edge_row_is_hidden_by_default_without_losing_forecasts(self):
        for sport, name in {"NFL": "QB1", "NBA": "PG1", "CBB": "MAD1", "CFB": "BCS1", "WNBA": "WNBA1"}.items():
            with self.subTest(sport=sport):
                html = render_comparison_table(ROW, sport, {"Baseline": CONTEXT})
                self.assertNotIn('aria-label="Edge"', html)
                self.assertIn(f'aria-label="{name}">{name}</th>', html)
                for label in ("Market", name, "Challenger"):
                    self.assertIn(f'aria-label="{label}"', html)
                self.assertIn("Projected Winner:", html)
                self.assertIn("by 2.29", html)
                self.assertNotIn("Over<br>36.5", html)

    def test_winner_grade_not_market_grade(self):
        html = render_comparison_table({**ROW, "Side Confidence": "B"}, "CFB", {"Baseline": CONTEXT})
        self.assertIn("TENN (B)</strong>", html)
        self.assertNotIn("+4 (B)", html)

    def test_nfl_half_only_and_challenger_total_missing(self):
        row = {**ROW, "First Half Margin": -1.5, "Challenger Status": "Tracked",
               "Challenger Model Margin": -3, "Challenger Projected Total": 90}
        nfl = render_comparison_table(row, "NFL")
        self.assertIn("IOWA<br>by 1.5", nfl)
        self.assertIn('</th><td>IOWA<br>by 3</td><td>&mdash;</td><td>&mdash;</td>', nfl)
        self.assertNotIn("IOWA<br>by 1.5", render_comparison_table(row, "CFB"))

    def test_missing_is_not_zero(self):
        html = render_comparison_table({"Game": "BUF @ LA"}, "NFL")
        self.assertNotIn("by 0", html)
        self.assertIn("Projected Winner: <strong>&mdash;</strong>", html)

    def test_zero_is_valid_and_equal_projection_has_no_edge(self):
        html = render_comparison_table({**ROW, "Model Margin": 0}, "NFL", {
            "Baseline": {"quotes": [{"home_spread": 0, "total": 40.5}]}}, show_edge=True)
        self.assertIn("Even", html)
        self.assertIn("TENN<br>PK", html)
        self.assertIn('aria-label="Edge">Edge</th><td>&mdash;</td>', html)

    def test_schedule_only_hides_all_projections(self):
        html = render_comparison_table({**ROW, "Snapshot Status": "Schedule Only"}, "NFL", {"Baseline": CONTEXT})
        self.assertNotIn("by 2.29", html)
        self.assertNotIn("Over<br>", html)

    def test_snapshot_projection_is_used_consistently(self):
        html = render_comparison_table({**ROW, "Model Margin": 20}, "NFL", {"Baseline": CONTEXT}, show_edge=True)
        self.assertIn("by 2.29", html)
        self.assertIn("IOWA<br>+4", html)
        self.assertNotIn("(C)", html)

    def test_sports_and_abbreviations(self):
        self.assertEqual(team_label("Los Angeles Lakers"), "LAL")
        self.assertEqual(team_label("Georgetown Hoyas", "GTWN"), "GTWN")
        for sport in ("NFL", "NBA", "CBB", "CFB", "WNBA"):
            self.assertIn("card-comparison", render_comparison_table(ROW, sport))

    def test_cbb_stored_challenger(self):
        html = render_comparison_table({**ROW, "Stored Challenger": {
            "challenger_status": "Tracked", "challenger_model_margin": -5}}, "CBB")
        self.assertIn("IOWA<br>by 5", html)

    def test_escape_untrusted_team_and_book(self):
        html = render_comparison_table({**ROW, "Home Abbreviation": "<img>"}, "CFB", {
            "Baseline": {**CONTEXT, "quotes": [{"book": "<script>", "home_spread": -4}]}})
        self.assertNotIn("<img>", html)
        self.assertNotIn("<script>", html)

    def test_card_wiring_scoped_to_requested_sports(self):
        tree = ast.parse(Path("app.py").read_text(encoding="utf-8-sig"))
        source = {node.name: ast.unparse(node) for node in tree.body if isinstance(node, ast.FunctionDef)}
        self.assertIn("render_game_card_comparison(row, 'NFL')", source["render_nfl_card"])
        self.assertNotIn("decision-stack", source["render_nfl_card"])
        self.assertIn("{'NBA', 'CBB', 'CFB', 'WNBA'}", source["render_wnba_card"])

    def test_signal_badges_can_be_restored_and_leave_other_sports_alone(self):
        tree = ast.parse(Path("app.py").read_text(encoding="utf-8-sig"))
        helper = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                      and n.name == "render_card_signal_badges")
        namespace = {"escape": escape, "SHOW_CARD_SIGNAL_BADGES": False,
                     "nfl_signal_class": lambda row: "badge-pass"}
        exec(compile(ast.Module(body=[helper], type_ignores=[]), "app.py", "exec"), namespace)
        render_badges = namespace["render_card_signal_badges"]
        row = {"Model Signal": "Watch", "Edge Score": 60, "Confidence": "C"}
        for sport in ("NFL", "NBA", "CBB", "CFB", "WNBA"):
            self.assertEqual(render_badges(row, sport), "")
        self.assertIn("Confidence C", render_badges(row, "NHL"))
        namespace["SHOW_CARD_SIGNAL_BADGES"] = True
        self.assertIn("Confidence C", render_badges(row, "NFL"))

    def test_nfl_card_renders_with_real_comparison_adapter(self):
        from streamlit.testing.v1 import AppTest
        tree = ast.parse(Path("app.py").read_text(encoding="utf-8-sig"))
        names = {"render_nfl_card", "render_game_card_comparison", "render_card_model_results", "render_card_signal_badges"}
        source = '''
import streamlit as st
import pandas as pd
import sqlite3
from html import escape
from game_card_comparison import render_comparison_table, SHOW_CARD_SIGNAL_BADGES
MODEL_BASELINES = {"NFL": "1.0.0"}
MARKET_RELEASES = {"NFL": "1.2.0-test"}
split_game_name = lambda game: game.split(" @ ")
game_anchor = lambda game: "game"
nfl_signal_class = lambda row: "badge-pass"
format_game_status_line = lambda row: "Scheduled"
should_show_game_result = lambda status: False
render_nfl_key_factor_panel = lambda *args: '<div class="edge-factor-panel">Stored NFL key factors</div>'
render_nfl_analysis = lambda *args, **kwargs: None
load_sport_market_history = lambda *args: []
'''
        source += "\n\n".join(ast.unparse(n) for n in tree.body
                                if isinstance(n, ast.FunctionDef) and n.name in names)
        source += f'\nrender_nfl_card({{**{ROW!r}, "Model Signal":"Watch", "Edge Score":60, "Status":"Scheduled"}})'
        app = AppTest.from_string(source).run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.expander), 1)
        self.assertNotIn('class="badge ', app.get("html")[0].proto.body)
        self.assertIn("Projected Winner:", app.get("html")[0].proto.body)
        self.assertNotIn("Stored NFL key factors", app.get("html")[0].proto.body)
        self.assertIn("Stored NFL key factors", app.expander[0].get("html")[0].proto.body)
        self.assertIn("analysis-key-factors", app.expander[0].get("html")[0].proto.body)


if __name__ == "__main__":
    unittest.main()
