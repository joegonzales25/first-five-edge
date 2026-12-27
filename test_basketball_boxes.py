import json
import os
import sqlite3
import unittest
from unittest.mock import patch

import pandas as pd

import basketball_boxes as boxes
import daily_reports
from challenger_totals import record_total_predictions, load_total_records
from market_forward import market_report
from test_challenger_totals import games, slate


def sample(game, sport):
    return {side: dict(points=game[side+"_score"], fg=25, fga=60, three=8, attempts=20,
                       ft=game[side+"_score"]-58, fta=25, orb=10, drb=22, tov=12,
                       minutes=boxes.PARAMS[sport][1]) for side in ("away", "home")}


class BasketballTests(unittest.TestCase):
    def test_minimum_games_and_distinct_opponents(self):
        for n, opponents, expected in ((20, 10, "A"), (19, 10, "B"), (20, 9, "B"),
                                       (12, 6, "B"), (11, 10, "C"), (12, 5, "C"),
                                       (6, 3, "C"), (5, 4, "D"), (20, 2, "D"),
                                       (3, 2, "D"), (2, 2, None), (10, 1, None)):
            self.assertEqual(boxes.maturity(n, opponents), expected)

    def test_sparse_opponent_sets_limit_matchup_and_show_on_card(self):
        from game_card_comparison import render_comparison_table
        for sport in boxes.PARAMS:
            history = games()
            involves_b = history.away_team.eq("B") | history.home_team.eq("B")
            history = pd.concat([history.loc[~involves_b], history.loc[involves_b].head(3)])
            cached = {g["game_id"]: sample(g, sport) for g in history.to_dict("records")}
            fit = boxes.ratings(history, cached, sport)
            profiles = fit[0]
            self.assertEqual(profiles["B"]["games"], 3)
            self.assertEqual(profiles["B"]["maturity"], "D")
            row = slate().iloc[0].to_dict()
            prediction = boxes.forecast(row, fit, sport, "2026-11-01")
            calc = prediction["Challenger Calculation"]
            self.assertEqual(boxes.stored_maturity(calc), "D")
            self.assertTrue(json.loads(calc)["tracking_only"])
            self.assertEqual(json.loads(calc)["away"]["maturity"], "C")
            contexts = {"Challenger": {"quotes": [], "model_margin": 4, "maturity": "D"},
                        "Challenger Total": {"quotes": [], "projected_total": 150, "calculation": calc}}
            html = render_comparison_table(row, sport, contexts)
            self.assertEqual(html.count("(D)"), 2)
            self.assertIn("experimental tracking only", html)
            self.assertIsNone(boxes.stored_maturity('{"away_games": 50}'))

    def test_validated_final_overtime_and_team_mapping(self):
        stats = {"fieldGoalsMade-fieldGoalsAttempted": "25-60",
                 "threePointFieldGoalsMade-threePointFieldGoalsAttempted": "8-20",
                 "freeThrowsMade-freeThrowsAttempted": "12-18",
                 "offensiveRebounds": "10", "defensiveRebounds": "22", "totalTurnovers": "12"}
        teams = [{"team": {"id": s}, "homeAway": s, "statistics":
                  [{"name": k, "displayValue": v} for k, v in stats.items()]} for s in ("home", "away")]
        contest = {"status": {"type": {"completed": True}}, "competitors":
                   [dict(t, score="70", linescores=[{}]*5) for t in teams]}
        data = {"header": {"id": "1", "competitions": [contest]}, "boxscore": {"teams": teams[::-1]}}
        game = {"game_id": "1", "away_score": 70, "home_score": 70}
        box = boxes.parse_box(data, game, "NBA")
        self.assertEqual(box["home"]["minutes"], 53)
        a, _ = boxes.metrics(box, "NBA")
        self.assertAlmostEqual(a["pace"], (60 + .44*18 - 10 + 12)*48/53)
        self.assertAlmostEqual(a["efg"], 29/60)
        with self.assertRaises(ValueError):
            boxes.parse_box(data, dict(game, game_id="2"), "NBA")
        contest["status"]["type"]["completed"] = False
        with self.assertRaises(ValueError):
            boxes.parse_box(data, game, "NBA")

    def test_batch_cache_and_retry(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        with patch.object(boxes, "fetch_box", side_effect=sample) as fetch:
            boxes.collect(db, "NBA", 2026, games())
            boxes.collect(db, "NBA", 2026, games())
            self.assertEqual(fetch.call_count, 24)
        with patch.object(boxes, "fetch_box", return_value=None) as fetch:
            for _ in range(2):
                self.assertEqual(boxes.collect(db, "CBB", 2026, games()), {})
            self.assertEqual(fetch.call_count, 24)

    def test_three_leagues_no_price_or_baseline_input(self):
        history = games()
        for sport in boxes.PARAMS:
            cached = {g["game_id"]: sample(g, sport) for g in history.to_dict("records")}
            fit = boxes.ratings(history, cached, sport)
            row = slate().iloc[0].to_dict()
            p = boxes.forecast(row, fit, sport, "2026-11-01")
            self.assertEqual(p["Challenger Model Version"], boxes.SPREAD)
            self.assertEqual(p["Challenger Total Version"], boxes.TOTAL)
            calc = json.loads(p["Challenger Calculation"])
            self.assertAlmostEqual(sum(calc["game_effects"].values()), p["Challenger Model Margin"], delta=.005001)
            self.assertAlmostEqual(sum(calc["total_effects"].values()), p["Challenger Total Projection"], delta=.005001)
            self.assertEqual(p, boxes.forecast({**row, "Market Line": 99, "Model Margin": -50},
                                               fit, sport, "2026-11-01"))
            self.assertFalse(boxes.forecast(row, boxes.ratings(history.head(), cached, sport),
                                            sport, "2026-11-01"))

    def test_frozen_market_and_winner_grades(self):
        for sport in ("NBA", "WNBA"):
            db = sqlite3.connect(":memory:")
            self.addCleanup(db.close)
            row = slate().iloc[0].to_dict()
            row.update({"Challenger Total Version": boxes.TOTAL, "Challenger Total Status": "Tracked",
                        "Challenger Total Projection": 148, "Challenger Total Calculation": json.dumps(
                            dict(spread_version=boxes.SPREAD, margin=4, winner="B", maturity="D")),
                        "Market Context": json.dumps({"captured_at": "2026-11-01T16:00Z", "event_id": "future",
                            "quotes": [{"book": "DraftKings", "home_spread": -3, "total": 145}]})})
            def record(hour):
                record_total_predictions(db, sport, pd.DataFrame([row]), "2026-11-01", "m", "b",
                                         f"2026-11-01T{hour}:00Z")
            record(16)
            row["Challenger Total Projection"] = 120
            row["Challenger Total Calculation"] = "{}"
            record(17)
            row.update({"Status": "Final", "Home Score": 76, "Away Score": 74})
            record(23)
            markets = boxes.rows(db.execute("SELECT * FROM market_forward_snapshots"))
            self.assertEqual({r["Market"]: r["Result"] for r in market_report(markets)},
                             {"Spread": "Miss", "Total": "Cover"})
            totals = load_total_records(db, sport)
            self.assertEqual(totals[0]["projected_total"], 148)
            with patch.object(daily_reports, "read_table", side_effect=[[], markets, totals]), \
                    patch(sport.lower()+"_model_history.connect", return_value=db):
                report, _ = daily_reports.collect_sport(sport)
            self.assertEqual([r["Result"] for r in report if r["Market"] == "Side"], ["Correct"])
            self.assertEqual([r["Challenger Maturity"] for r in report], ["D"] * 4)

    def test_usage(self):
        with patch.dict(os.environ, TURSO_ORG_SLUG="example", TURSO_PLATFORM_TOKEN="test"), \
                patch("requests.get") as get:
            get.return_value.json.return_value = {"organization": {"usage": {
                "rows_read": 475000000, "rows_written": 8500000, "storage_bytes": 3500000000}}}
            self.assertEqual(list(daily_reports.usage_report()["Status"]), ["95%+", "85%+", "70%+"])
            get.return_value.json.return_value = {}
            self.assertEqual(daily_reports.usage_report().iloc[0]["Status"], "Usage unavailable")
