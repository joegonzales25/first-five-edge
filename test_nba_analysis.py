from datetime import date
import unittest
from unittest.mock import patch

import pandas as pd

from nba_agent import build_current_slate, nba_game_history_entry
from nba_data import normalize_nba_events
from test_cfb_analysis_layout import render, ROW


def game(index, when, away="Alpha", home="Beta", completed=True, away_score=110, home_score=100):
    return {"game_id": str(index), "season": 2027, "game_date_dt": pd.Timestamp(when),
            "away_team": away, "home_team": home, "completed": completed,
            "away_score": away_score, "home_score": home_score,
            "away_rest": 1, "home_rest": 2, "status": "Final" if completed else "Scheduled"}


class NBAAnalysisTests(unittest.TestCase):
    def test_last_five_are_newest_first_and_exclude_current_future_and_unfinished(self):
        games = [game(i, f"2026-12-{i:02d}T23:00Z") for i in range(1, 8)]
        games.extend([
            game("live", "2026-12-08T23:00Z", completed=False, away_score=None, home_score=None),
            game("current", "2026-12-10T23:00Z"),
            game("future", "2026-12-11T23:00Z"),
        ])
        frame = pd.DataFrame(games)
        with patch("nba_agent.load_nba_current_season", return_value=frame):
            slate, _ = build_current_slate(slate_date=date(2026, 12, 10))
        row = slate.iloc[0]
        away = row["Away Last 5 Results"]
        home = row["Home Last 5 Results"]
        self.assertEqual([g["Date"] for g in away], ["12/07", "12/06", "12/05", "12/04", "12/03"])
        self.assertEqual(away[0]["Opponent"], "@ Beta")
        self.assertEqual(away[0]["Result"], "W")
        self.assertEqual(away[0]["Score"], "110-100")
        self.assertEqual(home[0]["Opponent"], "vs Alpha")
        self.assertEqual(home[0]["Result"], "L")
        self.assertEqual(home[0]["Score"], "100-110")
        self.assertEqual(row["Away Prior Games"], 7)
        with patch("nba_agent.load_nba_current_season", return_value=frame), \
                patch("nba_agent.nba_game_history_entry", return_value=None):
            without_history, _ = build_current_slate(slate_date=date(2026, 12, 10))
        for column in ("Model Margin", "Projected Total", "Side Edge", "Scoring Edge", "Confidence", "Edge Score"):
            self.assertEqual(row[column], without_history.iloc[0][column])

    def test_empty_history_neutral_site_and_eastern_dates(self):
        event = game(1, "2026-12-02T01:00Z")
        event["neutral_site"] = True
        result = nba_game_history_entry(event, "away")
        self.assertEqual(result["Date"], "12/01")
        self.assertEqual(result["Opponent"], "vs (N) Beta")
        event["completed"] = False
        self.assertIsNone(nba_game_history_entry(event, "away"))
        with patch("nba_agent.load_nba_current_season", return_value=pd.DataFrame([
                game("current", "2026-12-10T23:00Z", completed=False, away_score=None, home_score=None)])):
            slate, _ = build_current_slate(slate_date=date(2026, 12, 10))
        self.assertEqual(slate.iloc[0]["Away Last 5 Results"], [])

    def test_invalid_and_tied_scores_are_not_results(self):
        for away_score in (None, -1, float("inf"), 100.5, 100):
            self.assertIsNone(nba_game_history_entry(game(1, "2026-12-01T23:00Z", away_score=away_score), "away"))

    def test_neutral_site_survives_normalization(self):
        event = {"id": "1", "date": "2026-12-01T23:00Z", "season": {"year": 2027, "type": 2},
                 "competitions": [{"neutralSite": True, "competitors": [
                     {"homeAway": "away", "team": {"displayName": "Alpha"}},
                     {"homeAway": "home", "team": {"displayName": "Beta"}},
                 ]}]}
        self.assertTrue(normalize_nba_events([event]).iloc[0]["neutral_site"])

    def test_card_matches_cbb_history_format_without_a_challenger(self):
        history = nba_game_history_entry(game(1, "2026-12-01T23:00Z"), "away")
        row = {**ROW, "Sport": "NBA", "Away Last 5 Results": [history], "Home Last 5 Results": [],
               "Away Prior Games": 12, "Home Prior Games": 11, "Rest Edge": 1}
        app = render(row)
        self.assertFalse(app.exception)
        self.assertEqual([e.label for e in app.expander], [
            "Analysis: Iowa @ Tennessee", "Team & Matchup", "PG1", "Challenger",
        ])
        self.assertTrue(all(not e.proto.expanded for e in app.expander))
        team = "\n".join(x.value for x in app.expander[1].markdown)
        model = "\n".join(x.value for x in app.expander[2].markdown)
        self.assertIn("Last 5 Game Results", team)
        self.assertIn("Home Rest Advantage (days)", team)
        self.assertNotIn("Model Detail", team)
        self.assertIn("Other Sport Market", model)
        self.assertIn("Stored factor", model)
        self.assertIn("Model Detail", model)
        self.assertNotIn("Last 5 Game Results", model)
        headings = "\n".join(x.value for x in app.markdown)
        for label in ("Last 5 Game Results", "Key Factors", "Model Detail", "Home Rest Advantage (days)"):
            self.assertIn(label, headings)
        self.assertNotIn("Challenger Track", headings)
        self.assertTrue(any("no recent completed games" in x.value for x in app.caption))
        # The existing CBB table renderer supplies the same columns and W/L badge.
        html = "\n".join(x.proto.body for x in app.get("html"))
        self.assertIn("last-five-table", html)
        self.assertIn("result-win", html)
        self.assertIn("110-100", html)

    def test_grouped_analysis_handles_missing_history_and_final_results(self):
        app = render({**ROW, "Sport": "NBA", "Status": "Final",
                      "Side Result": "Correct", "Scoring Result": "Missed"})
        self.assertFalse(app.exception)
        self.assertEqual(len(app.expander), 4)
        self.assertEqual(len(app.expander[1].caption), 2)
        self.assertIn("Unavailable", "\n".join(x.value for x in app.expander[1].markdown))
        model = "\n".join(x.value for x in app.expander[2].markdown)
        self.assertIn("Side Edge Result | Correct", model)
        self.assertIn("Scoring Environment Result | Missed", model)


if __name__ == "__main__":
    unittest.main()
