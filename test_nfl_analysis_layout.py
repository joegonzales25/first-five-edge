import ast
from pathlib import Path
import unittest

from streamlit.testing.v1 import AppTest


ROW = {
    "Game": "BUF @ NYJ",
    "Decision State": "Model Ready",
    "Feature Readiness": "Model Ready",
    "Stadium": "Test Stadium",
    "Roof": "outdoors",
    "Surface": "grass",
    "Side Edge": "BUF Edge",
    "Scoring Edge": "Neutral Scoring Environment",
    "Early Edge": "BUF Watch",
    "Edge Score": 80,
    "Confidence": "A",
    "Model Margin": -8,
    "Projected Total": 44,
    "League Total Baseline": 45,
    "Away Score": 24,
    "Home Score": 17,
    "Winner Result": "Correct",
    "Scoring Result": "No Signal",
    "Margin Error": 1,
    "Total Error": 3,
}


def render(row, historical=False):
    tree = ast.parse(Path("app.py").read_text(encoding="utf-8-sig"))
    names = {"render_nfl_analysis", "render_nfl_analysis_sections", "render_qb1_details"}
    functions = "\n\n".join(
        ast.unparse(node) for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name in names
    )
    source = '''
import streamlit as st
import pandas as pd
from model_info import MODEL_NAMES
render_nfl_key_factor_panel = lambda *args: "<div>QB1 factors</div>"
split_game_name = lambda game: game.split(" @ ")
format_snapshot_time = str
def render_sport_market_comparison(row, sport, track):
    st.markdown("### Model vs Market" if track == "Baseline" else "### Challenger vs Market")
def render_nfl_pregame_comparison(row):
    st.markdown("### Pregame Team Comparison")
    st.markdown("### Last 5 Game Results")
def render_nfl_weather(row):
    st.markdown("### Pregame Weather")
def nfl_analysis_sections(row):
    return [
        {"section": "Offense Edge", "signal": "BUF Edge", "detail": "Stored model detail"},
        {"section": "Player Availability", "signal": "Not yet modeled", "detail": "Stored availability detail"},
    ]
'''
    source += functions
    source += '\nwith st.expander("Analysis: BUF @ NYJ"):\n'
    source += f"    render_nfl_analysis({row!r}, historical={historical!r})\n"
    return AppTest.from_string(source).run()


def markdown(container):
    return "\n".join(item.value for item in container.markdown)


class NFLAnalysisLayoutTests(unittest.TestCase):
    def test_current_card_groups_existing_content_in_collapsed_subexpanders(self):
        app = render(ROW)
        self.assertFalse(app.exception)
        self.assertEqual([e.label for e in app.expander], [
            "Analysis: BUF @ NYJ", "Team & Matchup", "QB1", "Challenger",
        ])
        self.assertTrue(all(not e.proto.expanded for e in app.expander))
        team, model = app.expander[1], app.expander[2]
        for heading in ("Pregame Team Comparison", "Last 5 Game Results", "Venue",
                        "Test Stadium", "Pregame Weather", "Player Availability"):
            self.assertIn(heading, markdown(team))
            self.assertNotIn(heading, markdown(model))
        for heading in ("Model vs Market", "Schedule & Readiness", "Feature Snapshot",
                        "Edge Breakdown", "First Half Watch",
                        "Baseline Model Detail"):
            self.assertIn(heading, markdown(model))
            self.assertNotIn(heading, markdown(team))
        self.assertNotIn("Challenger", markdown(model))
        self.assertIn("QB1 factors", model.get("html")[0].proto.body)
        self.assertIn("Challenger Track", markdown(app.expander[3]))
        self.assertIn("Challenger vs Market", markdown(app.expander[3]))

    def test_historical_card_keeps_result_review_and_model_detail(self):
        app = render(ROW, historical=True)
        self.assertFalse(app.exception)
        self.assertNotIn("Pregame Team Comparison", markdown(app.expander[1]))
        self.assertIn("Pregame Weather", markdown(app.expander[1]))
        self.assertIn("Result Review", markdown(app.expander[2]))
        self.assertIn("BUF 24 - NYJ 17", markdown(app.expander[2]))
        self.assertIn("Baseline Model Detail", markdown(app.expander[2]))

    def test_schedule_only_card_preserves_pending_state(self):
        app = render({"Game": "BUF @ NYJ", "Snapshot Status": "Schedule Only",
                      "Decision State": "Awaiting Features"})
        self.assertFalse(app.exception)
        self.assertIn("Venue", markdown(app.expander[1]))
        self.assertIn("Schedule & Readiness", markdown(app.expander[2]))
        self.assertEqual(len(app.info), 1)
        self.assertNotIn("Baseline Model Detail", markdown(app.expander[2]))
        self.assertNotIn("Pregame Weather", markdown(app.expander[1]))


if __name__ == "__main__":
    unittest.main()
