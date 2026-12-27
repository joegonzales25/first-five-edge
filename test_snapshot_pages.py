from datetime import datetime
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st
from streamlit.testing.v1 import AppTest

from basketball_cards import basketball_cards
from cbb_model_history import prediction_values
import snapshot_cbb_slate as job


class SnapshotPages(TestCase):
    def test_current_cards_without_sports_apis(self):
        day = datetime.now(ZoneInfo("America/New_York")).date()
        game = dict(game_id="101", slate_date=str(day), season=day.year, week=1,
                    game="BUF @ NE", away_team="BUF", home_team="NE", status="Scheduled",
                    edge_score=60, confidence="C", league_total_baseline=49, rest_edge=0,
                    home_prior_games=10, away_prior_games=10, game_time="5 PM",
                    scheduled_kickoff=f"{day}T22:00:00Z", updated_at=f"{day}T12:00:00Z",
                    model_signal="Pass", side_edge="Pass", scoring_edge="Neutral Scoring Environment",
                    market="Full Game", model_margin=3, projected_total=50, away_rank=None, home_rank=3,
                    away_conference="ACC", home_conference="SEC", predicted_winner="NE")
        self.addCleanup(st.cache_data.clear)
        for sport in ("CBB", "CFB", "NFL", "WNBA"):
            st.cache_data.clear()
            name = sport.lower()
            with self.subTest(sport=sport), \
                    patch(f"{name}_model_history.load_{name}_history", return_value=[game]) as history, \
                    patch("nfl_schedule_store.load_nfl_schedule_inventory", return_value=[game]), \
                    patch("nfl_schedule_store.load_latest_nfl_features", return_value=[]), \
                    patch("market_forward.load_market_snapshots", return_value=[]) as markets, \
                    patch("requests.sessions.Session.request", side_effect=AssertionError("Unexpected HTTP")) as net:
                app = AppTest.from_file("app.py", default_timeout=15)
                app.query_params["sport"] = sport
                app.run()
                self.assertFalse(app.exception or app.error)
                captions = [item.value for item in app.caption]
                self.assertIn("1 of 1", captions)
                self.assertTrue(any("Snapshot as of:" in text and "N/A" not in text for text in captions))
                self.assertEqual(markets.call_count, 1)
                if sport == "NFL":
                    self.assertFalse(any(text.startswith("Schedule as of:") for text in captions))
                    self.assertEqual(sum(text.startswith("Snapshot as of:") for text in captions), 1)
                    self.assertEqual(history.call_args.kwargs["game_ids"], ["101"])
                else:
                    self.assertEqual(str(history.call_args.kwargs["slate_date"]), str(day))
                net.assert_not_called()

    def test_cbb_details_round_trip_only_for_new_games(self):
        slate = pd.DataFrame([{"Game ID": key, "Status": "Scheduled", "Game": "A @ B",
                               "Away": "A", "Home": "B", "Key Factors List": ["Rest"]}
                              for key in ("known", "new")])
        metadata = pd.DataFrame([dict(game_id="new", away_rank=2, home_rank=None,
                                      away_conference="ACC", home_conference="SEC")])
        details = slate.iloc[1:].copy()
        details["Away Last 5 Results"] = [[{"Score": "70-60"}]]
        details["Home Last 5 Results"] = [[]]
        with patch.object(job, "load_cbb_history", return_value=[{"game_id": "known"}]), \
                patch.object(job, "load_cbb_team_filter_metadata", return_value=(metadata, [])), \
                patch.object(job, "attach_cbb_game_history", return_value=details) as schedules:
            result = job.add_card_details(slate, "2026-12-26", SimpleNamespace(model_version="v", market_version="m"))
            self.assertEqual(schedules.call_args.args[0]["Game ID"].tolist(), ["new"])
        saved = prediction_values(result.iloc[1], "2026-12-26", "m", "v", "2026-12-26T12:00Z")
        card = basketball_cards("CBB", [saved], []).iloc[0]
        self.assertEqual(card["Away Last 5 Results"], [{"Score": "70-60"}])
        self.assertEqual(card["Away Rank"], 2)
        self.assertEqual(card["Home Conference"], "SEC")
        self.assertEqual(card["Key Factors List"], ["Rest"])
