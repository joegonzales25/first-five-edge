import ast
from pathlib import Path
import unittest

from streamlit.testing.v1 import AppTest


ROW = {
    "Sport": "CFB", "Game": "Iowa @ Tennessee", "Away": "Iowa", "Home": "Tennessee",
    "Game Scope": "CFP", "Model Signal": "Iowa", "Side Edge": "Iowa Watch",
    "Scoring Edge": "Low Scoring Environment", "Early Edge": "Pass",
    "Edge Score": 12, "Confidence": "C", "Model Margin": 2.29,
    "Projected Total": 35, "League Total Baseline": 50,
    "Status": "Scheduled", "Key Factors List": ["Stored factor"],
}


def render(row):
    tree = ast.parse(Path("app.py").read_text(encoding="utf-8-sig"))
    names = {"render_cfb_analysis", "render_nba_analysis", "render_projection_analysis", "render_wnba_card",
             "cfb_availability_notice", "render_last_five_results", "render_card_signal_badges"}
    source = '''
import streamlit as st
from model_info import MODEL_NAMES
from html import escape
from game_card_comparison import render_comparison_table, SHOW_CARD_SIGNAL_BADGES
render_game_card_comparison = lambda row, sport: render_comparison_table(row, sport)
render_card_model_results = lambda *args: ""
get_row_value = lambda row, name, default=None: row.get(name, default)
game_card_title = lambda row: row["Game"]
format_local_card_time = lambda row: "Stored kickoff"
nfl_signal_class = lambda row: "badge-pass"
mls_signal_segment = lambda *args: "Pass"
render_cfb_inline_results = lambda row: ("", "", "")
render_wnba_result_strip = lambda row: '<div>Separate Model Results panel</div>'
render_wnba_key_factors = lambda row: '<div class="key-factors">Stored card key factors</div>'
market_discovery_labels = lambda row: []
def render_cfb_market_comparison(row):
    st.markdown("### Model vs Market")
    st.caption("No pregame market quote captured.")
def render_sport_market_comparison(row, sport, track):
    if track == "Challenger":
        st.markdown("### Challenger Market")
    elif sport == "CFB":
        render_cfb_market_comparison(row)
    else:
        st.markdown("### Other Sport Market")
def render_nfl_pregame_comparison(row):
    st.markdown("### Pregame Team Comparison")
    st.markdown("### Offense")
    st.markdown("### Defense")
    st.markdown("### Last 5 Game Results")
'''
    source += "\n\n".join(ast.unparse(n) for n in tree.body
                            if isinstance(n, ast.FunctionDef) and n.name in names)
    source += f"\nrender_wnba_card({row!r})\n"
    return AppTest.from_string(source).run()


class CFBAnalysisLayoutTests(unittest.TestCase):
    def test_card_key_factors_are_inside_named_model(self):
        from model_info import MODEL_NAMES
        for sport in ("NBA", "CBB", "CFB", "WNBA"):
            with self.subTest(sport=sport):
                app = render({**ROW, "Sport": sport})
                self.assertFalse(app.exception)
                html = app.get("html")
                self.assertNotIn('class="badge ', html[0].proto.body)
                self.assertNotIn("Separate Model Results panel", html[0].proto.body)
                self.assertIn('class="game-title"', html[0].proto.body)
                self.assertIn("Stored kickoff", html[0].proto.body)
                self.assertNotIn("Stored card key factors", html[0].proto.body)
                self.assertEqual([e.label for e in app.expander[1:]],
                                 ["Team & Matchup", MODEL_NAMES[sport], "Challenger"])
                self.assertTrue(all(not e.proto.expanded for e in app.expander))
                self.assertNotIn("Stored factor", html[0].proto.body)
                model = "\n".join(x.value for x in app.expander[2].markdown)
                self.assertIn("Stored factor", model)
                self.assertNotIn("Challenger Market", model)
                self.assertIn("Challenger Market", app.expander[3].markdown[0].value)

    def test_cfb_card_has_three_collapsed_groups_inside_existing_analysis(self):
        app = render(ROW)
        self.assertFalse(app.exception)
        self.assertEqual([e.label for e in app.expander], [
            "Analysis: Iowa @ Tennessee", "Team & Matchup", "BCS1", "Challenger",
        ])
        self.assertTrue(all(not e.proto.expanded for e in app.expander))
        team = "\n".join(x.value for x in app.expander[1].markdown)
        model = "\n".join(x.value for x in app.expander[2].markdown)
        for label in ("Pregame Team Comparison", "Offense", "Defense", "Last 5 Game Results",
                      "Player Availability"):
            self.assertIn(label, team)
            self.assertNotIn(label, model)
        for label in ("Model vs Market", "Model Detail", "Full Game Edge Result",
                      "Scoring Environment Result", "First Half", "Edge Score", "Confidence",
                      "Model Margin", "2.29", "Projected Total", "League Total Baseline"):
            self.assertIn(label, model)
        self.assertIn("No pregame market quote captured.",
                      " ".join(x.value for x in app.expander[2].caption))

    def test_bowl_group_keeps_specific_availability_warning(self):
        app = render({**ROW, "Game Scope": "Bowl"})
        self.assertFalse(app.exception)
        self.assertIn("opt-outs, transfers and coaching changes",
                      " ".join(x.value for x in app.expander[1].caption))

    def test_locked_card_preserves_results(self):
        app = render({**ROW, "Snapshot Status": "Locked", "Status": "Final",
                      "Side Result": "Correct", "Scoring Result": "Missed"})
        self.assertFalse(app.exception)
        model = "\n".join(x.value for x in app.expander[2].markdown)
        self.assertIn("Full Game Edge Result | Correct", model)
        self.assertIn("Scoring Environment Result | Missed", model)

    def test_wnba_keeps_model_detail(self):
        app = render({**ROW, "Sport": "WNBA"})
        self.assertFalse(app.exception)
        self.assertEqual(app.expander[2].label, "WNBA1")
        text = "\n".join(x.value for x in app.expander[2].markdown)
        self.assertIn("Stored factor", text)
        self.assertIn("Model Detail", text)


if __name__ == "__main__":
    unittest.main()
