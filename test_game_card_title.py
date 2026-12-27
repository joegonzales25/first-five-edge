import ast
import json
from pathlib import Path
import unittest

import pandas as pd
from basketball_cards import basketball_cards, encode_card_context
from team_records import card_title_html, football_record, overall_record


class GameCardTitleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tree = ast.parse(Path("app.py").read_text(encoding="utf-8"))
        function = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "game_card_title")
        namespace = {"pd": pd}
        exec(compile(ast.Module(body=[function], type_ignores=[]), "app.py", "exec"), namespace)
        cls.format_title = staticmethod(namespace["game_card_title"])

    def row(self, **values):
        return {"Sport": "CBB", "Game": "Away @ Home", "Away": "Away", "Home": "Home", **values}

    def test_ranked_teams_show_rank_without_mutating_matchup(self):
        row = self.row(**{"Away Rank": 2.0, "Home Rank": "25"})
        self.assertEqual(self.format_title(row), "#2 Away @ #25 Home")
        self.assertEqual(row["Game"], "Away @ Home")

    def test_either_team_can_be_ranked(self):
        self.assertEqual(self.format_title(self.row(**{"Home Rank": 7})), "Away @ #7 Home")
        self.assertEqual(self.format_title(self.row(**{"Away Rank": 1})), "#1 Away @ Home")

    def test_football_title_preserves_rank_and_ties(self):
        record = football_record([{"result": result} for result in "WWLT"])
        teams = {"Away": {"record": record}, "Home": {"record": football_record([])}}
        row = self.row(Sport="CFB", **{"Away Rank": 2, "Pregame Analysis": json.dumps({"teams": teams})})
        self.assertEqual(card_title_html(self.format_title(row), row), "#2 Away&nbsp;<small>(2-1-1)</small> @ Home")
        self.assertEqual(football_record([{"result": "W"}]), "1-0")

    def test_saved_basketball_records(self):
        record = overall_record({"records": [{"type": "home", "summary": "3-0"},
                                              {"type": "total", "summary": "5-2"}]})
        context = encode_card_context({"Away Record": record, "Home Record": "4-3"})
        saved = {"game_id": "1", "away_team": "A", "home_team": "B", "card_context": context}
        for sport in ("CBB", "NBA", "WNBA"):
            row = basketball_cards(sport, [saved], []).iloc[0]
            self.assertEqual(card_title_html("A @ B", row), "A&nbsp;<small>(5-2)</small> @ B&nbsp;<small>(4-3)</small>")

    def test_missing_or_invalid_records_keep_escaped_title(self):
        row = {"Pregame Analysis": "bad json", "Away Record": pd.NA, "Home Record": "<bad>"}
        self.assertEqual(card_title_html("A&M @ B", row), "A&amp;M @ B")

    def test_unranked_and_invalid_values_are_not_displayed(self):
        for rank in (None, float("nan"), pd.NA, "", "unranked", 0, 26, 99, 1.5, float("inf")):
            with self.subTest(rank=rank):
                self.assertEqual(self.format_title(self.row(**{"Away Rank": rank})), "Away @ Home")

    def test_other_sports_and_missing_names_preserve_original(self):
        self.assertEqual(self.format_title(self.row(Sport="NFL", **{"Away Rank": 2})), "Away @ Home")
        self.assertEqual(self.format_title({"Sport": "CBB", "Game": "Original"}), "Original")

    def test_cfb_ranks_and_unranked_teams(self):
        for ranks, expected in [
            ({"Away Rank": 5, "Home Rank": 12}, "#5 Away @ #12 Home"),
            ({"Away Rank": "25", "Home Rank": None}, "#25 Away @ Home"),
            ({"Away Rank": float("nan"), "Home Rank": 1.0}, "Away @ #1 Home"),
            ({"Away Rank": pd.NA, "Home Rank": 99}, "Away @ Home"),
        ]:
            with self.subTest(ranks=ranks):
                row = self.row(Sport="CFB", **ranks)
                self.assertEqual(self.format_title(row), expected)
                self.assertEqual(row["Game"], "Away @ Home")
        self.assertEqual(self.format_title({"Sport": "CFB", "Game": "Original"}), "Original")


if __name__ == "__main__":
    unittest.main()
