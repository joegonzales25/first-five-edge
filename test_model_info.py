import ast
from pathlib import Path
import unittest

from streamlit.testing.v1 import AppTest

from model_info import MODEL_DETAILS, MODEL_NAMES, model_info_markdown
from challenger_totals import SETTINGS, VERSION as TOTAL_VERSION
from cbb_challenger import VERSION as CBB_SPREAD_VERSION
from nfl_challenger import CHALLENGER_MODEL_VERSION as NFL_SPREAD_VERSION
import nfl_maturity


class ModelInfoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = Path("app.py").read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)
        cls.functions = {
            node.name: node for node in cls.tree.body if isinstance(node, ast.FunctionDef)
        }

    def test_agreed_names_and_unnamed_sports(self):
        self.assertEqual(MODEL_NAMES, {
            "MLB": "Ace", "NFL": "QB1", "NBA": "PG1", "CBB": "MAD1",
            "CFB": "BCS1", "WNBA": "WNBA1",
        })
        for sport in MODEL_DETAILS:
            text = model_info_markdown(sport, "fixture-version")
            self.assertIn(f"### {MODEL_NAMES.get(sport, 'Baseline')} | fixture-version", text)
            for heading in ("Model Scope", "Pick Factors", "Challenger", "Limitations"):
                self.assertIn(heading, text)
            self.assertNotIn("Kaizen", text)
            self.assertNotIn("Continuous Improvement", text)
            self.assertNotIn("Evaluation priority", text)
            self.assertNotIn("automatic model updates", text)

    def test_independent_challenger_versions_and_history_requirements(self):
        for sport, settings in SETTINGS.items():
            text = model_info_markdown(sport, "baseline-version")
            self.assertIn(nfl_maturity.TOTAL_VERSION if sport == "NFL" else TOTAL_VERSION, text)
            opponents = "two" if sport == "NFL" else "three"
            self.assertIn(f"Requires {settings['minimum_games']} games and {opponents} opponents", text)
            self.assertIn("No confidence grade is assigned", text)
        self.assertIn(NFL_SPREAD_VERSION, model_info_markdown("NFL", "baseline"))
        self.assertIn(CBB_SPREAD_VERSION, model_info_markdown("CBB", "baseline"))
        for sport in ("MLB", "MLS", "NHL"):
            text = model_info_markdown(sport, "baseline")
            self.assertNotIn(TOTAL_VERSION, text)
            self.assertIn("No independent Challenger is currently deployed", text)

    def test_model_specific_caveats_are_not_lost(self):
        self.assertIn("weather is context", model_info_markdown("NFL", "baseline"))
        self.assertIn("not measured possessions or pace", model_info_markdown("NBA", "baseline"))
        self.assertIn("Neutral sites", model_info_markdown("CBB", "baseline"))
        self.assertIn("Watch-capped", model_info_markdown("CFB", "baseline"))
        self.assertIn("not calibrated win probabilities", model_info_markdown("MLB", "baseline"))

    def test_all_existing_sidebar_entry_points_use_shared_renderer(self):
        for sport in set(MODEL_DETAILS) - {"MLB"}:
            node = self.functions[f"render_{sport.lower()}_model_info_sidebar"]
            self.assertEqual(len(node.body), 1)
            call = node.body[0].value
            self.assertEqual(call.func.id, "render_model_info_sidebar")
            self.assertEqual(call.args[0].value, sport)
        self.assertTrue(any(
            isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Name)
            and node.value.func.id == "render_model_info_sidebar"
            and node.value.args[0].value == "MLB"
            for node in self.tree.body
        ))

    def test_real_sidebar_renderer_displays_every_sport_without_data_access(self):
        renderer = ast.get_source_segment(self.source, self.functions["render_model_info_sidebar"])
        for sport in MODEL_DETAILS:
            with self.subTest(sport=sport):
                script = (
                    "import streamlit as st\n"
                    "from model_info import MODEL_NAMES, model_info_markdown\n"
                    f"MARKET_RELEASES = {{{sport!r}: 'market-version'}}\n"
                    f"MODEL_BASELINES = {{{sport!r}: 'baseline-version'}}\n"
                    f"{renderer}\nrender_model_info_sidebar({sport!r})\n"
                )
                app = AppTest.from_string(script).run(timeout=20)
                self.assertEqual(len(app.exception), 0)
                self.assertEqual(app.sidebar.title[0].value, f"{sport} Controls")
                self.assertEqual(app.sidebar.expander[0].label, f"{sport} Model Info")
                text = app.sidebar.markdown[0].value
                self.assertIn("Pick Factors", text)
                self.assertNotIn("Kaizen", text)
                self.assertNotIn("Evaluation priority", text)
                self.assertNotIn("Storage Backend", text)
                self.assertNotIn("Snapshots", text)


if __name__ == "__main__":
    unittest.main()
