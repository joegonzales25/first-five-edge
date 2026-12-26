import json
import sqlite3
from contextlib import closing, nullcontext
import unittest
from unittest.mock import patch

import pandas as pd

import nfl_scope
from nfl_agent import build_current_slate, load_nfl_schedule
from nfl_model_history import record_nfl_history
from market_forward import market_report
from test_cfb_market import context
from nfl_pregame_analysis import attach_pregame_analysis
from snapshot_nfl_slate import season_for_date, target_weeks
from daily_reports import summary
from test_daily_reports import record


def schedule():
    rows = []
    for week, kind, day, away, home in (
        (16, "REG", "2026-12-20", "A", "C"), (16, "REG", "2026-12-20", "B", "D"),
        (17, "REG", "2026-12-27", "A", "D"), (17, "REG", "2026-12-27", "B", "C"),
        (18, "REG", "2027-01-03", "A", "B"), (19, "WC", "2027-01-10", "A", "D"),
        (20, "DIV", "2027-01-17", "A", "B"), (21, "CON", "2027-01-24", "TBD", "B"),
        (22, "SB", "2027-02-07", "A", "B"), (1, "PRE", "2026-08-10", "B", "C"),
    ):
        rows.append(dict(game_id=f"{week}_{away}", season=2026, week=week, game_type=kind,
                         away_team=away, home_team=home, gameday=day, gametime="16:00", location="Home",
                         away_rest=7, home_rest=14 if week == 20 else 7,
                         away_score=28 if week < 20 else None, home_score=20 if week < 20 else None))
    with patch("nfl_agent.pd.read_csv", return_value=pd.DataFrame(rows)):
        return load_nfl_schedule()


class PlayoffTests(unittest.TestCase):
    def test_scope_and_january_season(self):
        games = schedule()
        self.assertEqual(len(games), 8)
        day = pd.Timestamp("2027-01-17").date()
        self.assertEqual(season_for_date(day), 2026)
        self.assertEqual(target_weeks(games, day, 0, 0), [(2026, 20)])
        for kind, label in nfl_scope.ROUNDS.items():
            self.assertEqual(nfl_scope.scope({"game_type": kind}), label)
            self.assertTrue(nfl_scope.matches(label, "Postseason"))
        self.assertFalse(nfl_scope.matches("Regular Season", "Postseason"))

    def test_divisional_history_and_context(self):
        games = schedule()
        slate, _ = build_current_slate(2026, 20, games=games)
        row = slate.iloc[0]
        self.assertEqual(row["Game Scope"], "Divisional")
        total = json.loads(row["Challenger Total Calculation"])
        self.assertEqual((total["away_games"], total["home_games"]), (4, 3))
        self.assertEqual(total["maturity"], "D")
        result = attach_pregame_analysis(slate, games, pd.DataFrame(), "2027-01-16T15:00Z")
        teams = json.loads(result.iloc[0]["Pregame Analysis"])["teams"]
        self.assertEqual(teams["A"]["playoff"]["Head-to-head"], "1-0-0")
        self.assertEqual(teams["B"]["playoff"]["Days since last game"], 14)
        self.assertEqual(teams["A"]["games"], 4)
        self.assertIsNone(teams["A"]["playoff"]["Run / pass"])

    def test_super_bowl_no_home_bonus(self):
        games = schedule()
        row = build_current_slate(2026, 22, games=games)[0].iloc[0]
        self.assertTrue(row["Neutral Site"])
        games.loc[games.week.eq(22), "location"] = "Neutral"
        other = build_current_slate(2026, 22, games=games)[0].iloc[0]
        self.assertEqual(row["Model Margin"], other["Model Margin"])

    def test_report_splits_rounds(self):
        rows = [{**record(), "Game Scope": label} for label in ("Regular Season", "Wild Card", "Divisional")]
        self.assertEqual(len(summary(pd.DataFrame(rows))), 3)

    def test_settlement_keeps_locked_round_and_forecast(self):
        slate = build_current_slate(2026, 20, games=schedule())[0]
        original = slate.iloc[0]["Model Margin"]
        slate["Market Context"] = json.dumps({**context(), "captured_at": "2027-01-17T17:00Z"})
        with closing(sqlite3.connect(":memory:")) as db, patch(
                "nfl_model_history.connect", return_value=nullcontext(db)):
            db.row_factory = sqlite3.Row
            record_nfl_history(slate, "market", "baseline", now=pd.Timestamp("2027-01-17T17:01Z"))
            final = slate.assign(Status="Final", **{"Model Margin": 100, "Game Scope": "Super Bowl",
                                 "Away Score": 20, "Home Score": 27, "Actual Total": 47, "Actual Winner": "B"})
            record_nfl_history(final, "market", "baseline", now=pd.Timestamp("2027-01-18T03:00Z"))
            stored = db.execute("SELECT * FROM nfl_model_history").fetchone()
            self.assertEqual(stored["model_margin"], original)
            self.assertEqual(stored["game_scope"], "Divisional")
            self.assertEqual(stored["snapshot_status"], "Locked")
            quotes = [dict(row) for row in db.execute("SELECT * FROM market_forward_snapshots")]
            self.assertEqual({r["Game Scope"] for r in market_report(quotes)}, {"Divisional"})
