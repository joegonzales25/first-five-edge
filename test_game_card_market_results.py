from copy import deepcopy
import ast
from pathlib import Path
from html.parser import HTMLParser
import re
import sqlite3
import unittest

from game_card_comparison import card_score_line, market_cell_result, render_comparison_table
from cfb_market import comparison_rows, decode_context


ROW = {
    "Game": "BUF @ DEN", "Away": "BUF", "Home": "DEN", "Status": "Final",
    "Away Score": 20, "Home Score": 18, "Snapshot Status": "Locked",
    "Scheduled Kickoff": "2026-11-21T18:00:00+00:00", "Model Margin": -1.55,
    "Projected Total": 46.89, "First Half Margin": -3,
    "Away First Half": 10, "Home First Half": 7,
}
CONTEXT = {
    "captured_at": "2026-11-21T17:00:00+00:00", "model_margin": -1.55,
    "projected_total": 46.89,
    "quotes": [{"book": "DraftKings", "home_spread": 3, "total": 53.5}],
}


def grade(row=ROW, context=CONTEXT, market="Game", projection=-1.55, quote=None):
    return market_cell_result(row, context, quote or context["quotes"][0], market, projection, "BUF", "DEN")


class MarketCellResultsTests(unittest.TestCase):
    def test_colored_cells_show_only_projection_and_keep_accessible_results(self):
        class Cells(HTMLParser):
            def __init__(self):
                super().__init__()
                self.current = None
                self.cells = []

            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                if tag == "td" and attrs.get("data-result"):
                    self.current = {"attrs": attrs, "text": ""}
                elif tag == "br" and self.current is not None:
                    self.current["text"] += " "

            def handle_data(self, data):
                if self.current is not None:
                    self.current["text"] += data

            def handle_endtag(self, tag):
                if tag == "td" and self.current is not None:
                    self.cells.append(self.current)
                    self.current = None

        for sport in ("NFL", "NBA", "CBB", "CFB", "WNBA"):
            with self.subTest(sport=sport):
                html = render_comparison_table(ROW, sport, {"Baseline": CONTEXT})
                parser = Cells()
                parser.feed(html)
                self.assertEqual([cell["text"] for cell in parser.cells], ["BUF -1.55", *(["BUF -3"] if sport == "NFL" else []), "46.89"])
                self.assertTrue(all(cell["attrs"]["title"] and cell["attrs"]["aria-label"] for cell in parser.cells))
                self.assertNotIn("comparison-cell-result", html)
                self.assertIn("BUF by at least 1.55: Win", parser.cells[0]["attrs"]["aria-label"])

    def test_independent_targets_for_baseline_and_challenger(self):
        challenger = {**deepcopy(CONTEXT), "model_margin": -5.4, "projected_total": None}
        html = render_comparison_table(ROW, "NFL", {"Baseline": CONTEXT, "Challenger": challenger})
        self.assertIn('data-result="Win">BUF<br>-1.55', html)
        self.assertIn("BUF by at least 1.55 &middot; Win", html)
        self.assertIn('data-result="Loss">BUF<br>-5.4', html)
        self.assertIn("BUF by at least 5.4 &middot; Loss", html)
        self.assertIn("Total at least 46.89 &middot; Loss", html)
        market = re.search(r'aria-label="Market".*?</tr>', html).group()
        self.assertNotIn("data-result", market)

    def test_final_score_below_winner_for_every_sport(self):
        for sport in ("NFL", "NBA", "CBB", "CFB", "WNBA"):
            with self.subTest(sport=sport):
                html = render_comparison_table(ROW, sport, {"Baseline": CONTEXT})
                self.assertIn("Final: BUF 20, DEN 18", html)
                self.assertLess(html.index("Projected Winner:"), html.index("Final: BUF"))
                self.assertLess(html.index("Final: BUF"), html.index("<table"))
                self.assertIn("BUF by at least 1.55 &middot; Win", html)

    def test_final_score_abbreviates_nba_teams(self):
        html = render_comparison_table({**ROW, "Away": "Philadelphia 76ers", "Home": "Los Angeles Lakers"}, "NBA")
        self.assertIn("Final: PHI 20, LAL 18", html)

    def test_live_has_no_score_or_full_game_grades(self):
        for status in ("In Progress", "Halftime", "1st Quarter", "2nd Half", "Overtime", "End of Period"):
            html = render_comparison_table({**ROW, "Status": status}, "NFL", {"Baseline": CONTEXT})
            self.assertIn('class="comparison-score">In Progress', html)
            self.assertNotIn("Final:", html)
            self.assertNotIn("data-result", html)

    def test_scheduled_postponed_cancelled_have_no_result_line_or_grade(self):
        for status in ("Scheduled", "Postponed", "Canceled", "Suspended"):
            html = render_comparison_table({**ROW, "Status": status}, "NFL", {"Baseline": CONTEXT})
            self.assertNotIn('class="comparison-score"', html)
            self.assertNotIn("data-result", html)

    def test_invalid_scores_remain_ungraded(self):
        for value in (None, float("nan"), float("inf"), -1, 1.5, True):
            with self.subTest(value=value):
                row = {**ROW, "Away Score": value, "Away First Half": None}
                html = render_comparison_table(row, "NFL", {"Baseline": CONTEXT})
                self.assertIn("Final score unavailable", html)
                self.assertNotIn("data-result", html)

    def test_valid_zero_score_is_shown(self):
        self.assertIn("Final: BUF 0, DEN 18", card_score_line({**ROW, "Away Score": 0}, "BUF", "DEN"))

    def test_market_push_does_not_override_projection_hit(self):
        html = render_comparison_table({**ROW, "Away Score": 21}, "NFL", {"Baseline": CONTEXT})
        self.assertIn('data-result="Win">BUF<br>-1.55', html)
        self.assertNotIn("comparison-result-push", html)

    def test_each_model_has_its_own_target_across_sports(self):
        row = {**ROW, "Game": "ILL @ UNC", "Away": "ILL", "Home": "UNC",
               "Away Score": 22, "Home Score": 27, "Model Margin": 1.18, "Projected Total": 48.94}
        for sport in ("NFL", "NBA", "CBB", "CFB", "WNBA"):
            for quotes in ([], [{"book": "DraftKings", "home_spread": -8.5, "total": 45.5}],
                           [{"book": "DraftKings", "home_spread": -1, "total": 55.5}]):
                with self.subTest(sport=sport, quotes=quotes):
                    contexts = {
                        "Baseline": {**CONTEXT, "model_margin": 1.18, "projected_total": 48.94, "quotes": quotes},
                        "Challenger Total": {**CONTEXT, "projected_total": 50.14, "quotes": quotes},
                    }
                    html = render_comparison_table(row, sport, contexts)
                    self.assertIn("Final: ILL 22, UNC 27 | Total: 49", html)
                    self.assertIn('data-result="Win">UNC<br>-1.18', html)
                    self.assertIn('data-result="Win">48.94', html)
                    self.assertIn('data-result="Loss">50.14', html)
        short = render_comparison_table({**row, "Home Score": 23}, "CFB")
        self.assertIn('data-result="Loss">UNC<br>-1.18', short)
        exact = render_comparison_table({**row, "Model Margin": 5, "Projected Total": 49}, "CFB")
        self.assertIn('data-result="Win">UNC<br>-5', exact)
        self.assertIn('data-result="Win">49', exact)

    def test_spread_loss_and_pickem(self):
        self.assertEqual(grade({**ROW, "Away Score": 28})["result"], "Loss")
        context = {**deepcopy(CONTEXT), "model_margin": 2}
        context["quotes"][0]["home_spread"] = 0
        result = grade(context=context, projection=2)
        self.assertEqual(result, {"selection": "DEN PK", "result": "Loss"})

    def test_total_over_under_and_push(self):
        for projection, expected in ((60, "Loss"), (40, "Win")):
            context = {**CONTEXT, "projected_total": projection}
            self.assertEqual(grade(context=context, market="Total", projection=projection)["result"], expected)
        context = deepcopy(CONTEXT)
        context["quotes"][0]["total"] = 38
        self.assertEqual(grade(context=context, market="Total", projection=46.89)["result"], "Push")

    def test_no_difference_no_line_or_no_frozen_projection_is_neutral(self):
        self.assertIsNone(grade(context={**CONTEXT, "model_margin": -3}, projection=-3))
        self.assertIsNone(grade(quote={"home_spread": None}))
        self.assertIsNone(grade(context={**CONTEXT, "model_margin": None}))
        self.assertIsNone(grade(projection=15))

    def test_unlocked_or_postkickoff_capture_cannot_grade(self):
        self.assertIsNone(grade({**ROW, "Snapshot Status": "Pregame"}))
        self.assertIsNone(grade(context={**CONTEXT, "captured_at": ROW["Scheduled Kickoff"]}))
        self.assertIsNone(grade(context={**CONTEXT, "captured_at": "bad timestamp"}))
        self.assertIsNone(grade({**ROW, "Scheduled Kickoff": None}))

    def test_snapshot_metadata_supplies_lock_and_cutoff(self):
        context = {**CONTEXT, "_snapshot": {"snapshot_status": "Locked",
                                          "scheduled_kickoff": ROW["Scheduled Kickoff"]}}
        self.assertEqual(grade({**ROW, "Snapshot Status": None, "Scheduled Kickoff": None}, context)["result"], "Win")

    def test_challenger_uses_its_own_target_and_no_diagnostic_total(self):
        challenger = {**deepcopy(CONTEXT), "model_margin": -0.5, "projected_total": None}
        challenger["quotes"][0]["home_spread"] = 1
        html = render_comparison_table({**ROW, "Challenger Projected Total": 99}, "NFL", {
            "Baseline": CONTEXT, "Challenger": challenger})
        self.assertIn("BUF by at least 1.55 &middot; Win", html)
        self.assertIn("BUF by at least 0.5 &middot; Win", html)
        self.assertNotIn(">99<", html)

    def test_challenger_total_requires_its_own_frozen_projection(self):
        challenger = {**CONTEXT, "model_margin": -5.4, "projected_total": 60}
        html = render_comparison_table(ROW, "CBB", {"Baseline": CONTEXT, "Challenger": challenger})
        self.assertIn('data-result="Loss">60</td>', html)
        self.assertIn("Total at least 60 &middot; Loss", html)

    def test_half_target_graded_even_without_market(self):
        self.assertIsNone(grade(market="Half", projection=-3))
        html = render_comparison_table(ROW, "NFL", {"Baseline": CONTEXT})
        self.assertIn('data-result="Win">BUF<br>-3</td>', html)

    def test_half_uses_halftime_scores_not_final_scores(self):
        context = deepcopy(CONTEXT)
        context["quotes"][0]["home_first_half_spread"] = 1.5
        self.assertEqual(grade(context=context, market="Half", projection=-3),
                         {"selection": "BUF -1.5", "result": "Win"})
        live = {**ROW, "Status": "In Progress"}
        self.assertIsNone(grade(live, context, market="Half", projection=-3))
        self.assertEqual(grade({**live, "First Half Result": "Correct"}, context,
                               market="Half", projection=-3)["result"], "Win")

    def test_quote_free_grading_requires_locked_projections(self):
        html = render_comparison_table(ROW, "WNBA")
        self.assertEqual(html.count("data-result"), 2)
        for status in ("Pregame", "Not Tracked", "Schedule Only"):
            html = render_comparison_table({**ROW, "Snapshot Status": status}, "WNBA")
            self.assertNotIn("data-result", html)
        late = {**CONTEXT, "captured_at": "2026-11-21T19:00:00+00:00"}
        self.assertNotIn("data-result", render_comparison_table(ROW, "WNBA", {"Baseline": late}))

    def test_snapshot_final_score_fallback_is_used_consistently(self):
        context = {**CONTEXT, "_snapshot": {"snapshot_status": "Locked", "status": "Final",
                   "scheduled_kickoff": ROW["Scheduled Kickoff"], "away_score": 20, "home_score": 18}}
        html = render_comparison_table({**ROW, "Away Score": None, "Home Score": None}, "NFL", {"Baseline": context})
        self.assertIn("Final: BUF 20, DEN 18", html)
        self.assertIn("BUF by at least 1.55 &middot; Win", html)

    def test_grading_matches_existing_forward_report_rules(self):
        outcomes = {"Cover": "Win", "Miss": "Loss", "Push": "Push"}
        for margin in (-14, -2, 0, 2, 14):
            for spread in (-7, -3, 0, 3, 7):
                context = deepcopy(CONTEXT)
                context["model_margin"] = margin
                context["quotes"][0]["home_spread"] = spread
                for report in comparison_rows(ROW, context):
                    market = "Game" if report["Market"] == "Spread" else "Total"
                    projection = margin if market == "Game" else context["projected_total"]
                    result = grade(context=context, market=market, projection=projection)
                    if report["Result"] == "No Difference":
                        self.assertIsNone(result)
                    else:
                        self.assertEqual(result["result"], outcomes[report["Result"]])

    def test_adapter_propagates_market_lock_and_cutoff_for_all_five_sports(self):
        tree = ast.parse(Path("app.py").read_text(encoding="utf-8-sig"))
        helper = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                      and n.name == "render_game_card_comparison")
        records = [{"game_id": "game", "track": "Baseline", "market_context": CONTEXT,
                    "snapshot_status": "Locked", "status": "Final",
                    "scheduled_kickoff": ROW["Scheduled Kickoff"], "away_score": 20, "home_score": 18}]
        namespace = {"decode_context": decode_context, "render_comparison_table": render_comparison_table,
                     "sqlite3": sqlite3, "MODEL_BASELINES": dict.fromkeys(("NFL", "NBA", "CBB", "CFB", "WNBA"), "test"),
                     "MARKET_RELEASES": dict.fromkeys(("NFL", "NBA", "CBB", "CFB", "WNBA"), "test"),
                     "load_sport_market_history": lambda sport, *args: records if sport != "WNBA" else []}
        exec(compile(ast.Module(body=[helper], type_ignores=[]), "app.py", "exec"), namespace)
        adapter = namespace["render_game_card_comparison"]
        for sport in ("NFL", "NBA", "CBB", "CFB", "WNBA"):
            with self.subTest(sport=sport):
                row = {**ROW, "Game ID": "game", "Market Context": CONTEXT}
                if sport in {"NFL", "NBA", "CBB"}:
                    row.update({"Snapshot Status": None, "Scheduled Kickoff": None})
                html = adapter(row, sport)
                self.assertIn("Final: BUF 20, DEN 18", html)
                self.assertIn("BUF by at least 1.55 &middot; Win", html)
        self.assertNotIn("_snapshot", CONTEXT)

    def test_market_panel_removal_preserves_other_sports(self):
        from test_cfb_analysis_layout import render, ROW as CARD_ROW
        app = render({**CARD_ROW, "Sport": "NHL"})
        self.assertFalse(app.exception)
        self.assertIn("Separate Model Results panel", app.get("html")[0].proto.body)


if __name__ == "__main__":
    unittest.main()
