import ast
from contextlib import nullcontext
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import Mock, patch

import pandas as pd
import requests

from nfl_weather import attach_nfl_weather, collect_weather, decode_weather, valid_weather_context
from nfl_model_history import record_nfl_history

NOW = "2026-12-13T17:00:00Z"
KICKOFF = "2026-12-13T18:00:00Z"
ROW = {"Game ID": "game", "Scheduled Kickoff": KICKOFF, "Status": "Scheduled",
       "Game": "A @ H", "Away": "A", "Home": "H", "Slate Date": "2026-12-13",
       "Model Margin": 8, "Projected Total": 45, "Predicted Winner": "H",
       "Side Edge": "H Edge", "Side Tracking Segment": "Official", "Confidence": "B"}
GAME = {"game_id": "game", "stadium_id": "TEST", "stadium": "Test Stadium", "roof": "outdoors"}
VENUES = {"TEST": {"stadium_name": "Test Stadium", "lat": 39.0, "lon": -77.0, "country": "United States"}}


def provider(url):
    if "/points/" in url:
        return {"properties": {"forecastHourly": "https://api.weather.gov/hourly",
                               "forecastGridData": "https://api.weather.gov/grid"}}
    if url.endswith("hourly"):
        return {"properties": {"updateTime": "2026-12-13T16:00Z", "periods": [{
            "startTime": KICKOFF, "endTime": "2026-12-13T19:00Z", "temperature": 40,
            "temperatureUnit": "F", "windSpeed": "10 mph", "windDirection": "NW",
            "probabilityOfPrecipitation": {"value": 60}, "shortForecast": "Rain"}]}}
    return {"properties": {"updateTime": "2026-12-13T16:00Z", **{
        key: {"uom": "wmoUnit:km_h-1", "values": [{"validTime": "2026-12-13T17:00Z/PT3H", "value": value}]}
        for key, value in [("windSpeed", 16.09344), ("windGust", 32.18688)]}}}


def forecast():
    with patch("nfl_weather.nws_json", side_effect=provider):
        return collect_weather(ROW, GAME, VENUES, now=NOW)


class NflWeatherTests(unittest.TestCase):
    def test_player_availability_placeholder_is_separate_from_weather(self):
        tree = ast.parse(Path("app.py").read_text(encoding="utf-8-sig"))
        function = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "nfl_analysis_sections")
        namespace = {"nfl_challenger_metric_rows": lambda *_: [],
                     "nfl_scoring_environment_detail": lambda _: "Scoring context",
                     "nfl_signal_agreement": lambda _: "Agreement"}
        exec(compile(ast.Module(body=[function], type_ignores=[]), "app.py", "exec"), namespace)
        sections = namespace["nfl_analysis_sections"]({})
        availability = next(s for s in sections if s["section"] == "Player Availability")
        self.assertEqual(availability["signal"], "Not yet modeled")
        self.assertIn("quarterback", availability["detail"])
        self.assertNotIn("weather", json.dumps(availability).lower())
        self.assertNotIn("Availability / Weather", [s["section"] for s in sections])

    def test_kickoff_hour_units_and_missing_fields(self):
        weather = forecast()
        self.assertEqual(weather["status"], "Forecast")
        self.assertEqual(weather["wind_mph"], 10)
        self.assertEqual(weather["wind_gust_mph"], 20)
        self.assertEqual(weather["temperature_f"], 40)
        self.assertEqual(weather["precipitation_probability"], 60)
        self.assertIsNotNone(valid_weather_context(json.dumps(weather), KICKOFF, NOW))

    def test_celsius_and_grid_failure_do_not_fabricate_gusts(self):
        def partial(url):
            payload = provider(url)
            if url.endswith("grid"):
                raise requests.HTTPError("unavailable")
            if url.endswith("hourly"):
                payload["properties"]["periods"][0].update(temperature=0, temperatureUnit="C", probabilityOfPrecipitation={"value": None})
            return payload
        with patch("nfl_weather.nws_json", side_effect=partial):
            weather = collect_weather(ROW, GAME, VENUES, NOW)
        self.assertEqual(weather["status"], "Forecast")
        self.assertEqual(weather["temperature_f"], 32)
        self.assertIsNone(weather["wind_gust_mph"])
        self.assertIsNone(weather["precipitation_probability"])

    def test_indoor_skips_provider_and_retractable_position_is_unknown(self):
        with patch("nfl_weather.nws_json", side_effect=provider) as get:
            indoor = collect_weather(ROW, {**GAME, "roof": "dome"}, VENUES, NOW)
            get.assert_not_called()
            retractable = collect_weather(ROW, {**GAME, "roof": "closed"}, VENUES, NOW)
        self.assertEqual(indoor["status"], "Indoor")
        self.assertEqual(retractable["roof_position"], "Unverified")
        self.assertIn("Retractable", retractable["exposure"])

    def test_international_unmapped_and_horizon_are_explicit_without_provider_calls(self):
        with patch("nfl_weather.nws_json") as get:
            international = collect_weather(ROW, GAME, {"TEST": {**VENUES["TEST"], "country": "Germany"}}, NOW)
            unknown = collect_weather(ROW, GAME, {}, NOW)
            distant = collect_weather({**ROW, "Scheduled Kickoff": "2026-12-23T18:00Z"}, GAME, VENUES, NOW)
        get.assert_not_called()
        self.assertIn("International", international["reason"])
        self.assertIn("coordinates", unknown["reason"])
        self.assertIn("horizon", distant["reason"])

    def test_past_and_live_games_never_fetch_weather(self):
        for row in [{**ROW, "Status": "In Progress"}, {**ROW, "Scheduled Kickoff": NOW}]:
            with patch("nfl_weather.load_stadium_locations") as locations:
                result = attach_nfl_weather(pd.DataFrame([row]), pd.DataFrame([GAME]), NOW)
            locations.assert_not_called()
            self.assertIsNone(result.iloc[0]["Weather Context"])

    def test_provider_errors_and_stale_issuance_are_safe(self):
        with patch("nfl_weather.nws_json", side_effect=requests.HTTPError("offline")):
            self.assertEqual(collect_weather(ROW, GAME, VENUES, NOW)["status"], "Unavailable")
        def stale(url):
            result = provider(url)
            if url.endswith("hourly"):
                result["properties"]["updateTime"] = "2026-12-11T16:00Z"
            return result
        with patch("nfl_weather.nws_json", side_effect=stale):
            self.assertEqual(collect_weather(ROW, GAME, VENUES, NOW)["status"], "Unavailable")

    def test_collection_preserves_all_prediction_columns(self):
        slate = pd.DataFrame([ROW])
        with patch("nfl_weather.load_stadium_locations", return_value=VENUES), patch("nfl_weather.nws_json", side_effect=provider):
            attached = attach_nfl_weather(slate, pd.DataFrame([GAME]), NOW)
        pd.testing.assert_frame_equal(attached[slate.columns], slate)
        self.assertEqual(decode_weather(attached.iloc[0]["Weather Context"])["status"], "Forecast")

    def test_storage_validation_rejects_future_postkickoff_and_wrong_hour(self):
        weather = forecast()
        self.assertIsNone(valid_weather_context(weather, KICKOFF, KICKOFF))
        self.assertIsNone(valid_weather_context({**weather, "captured_at": "2026-12-13T17:30Z"}, KICKOFF, NOW))
        self.assertIsNone(valid_weather_context(weather, "2026-12-13T19:00Z", NOW))
        self.assertIsNone(valid_weather_context({**weather, "forecast_end": KICKOFF}, KICKOFF, NOW))
        self.assertIsNone(valid_weather_context({**weather, "forecast_updated_at": "2026-12-13T17:01Z"}, KICKOFF, NOW))
        self.assertIsNone(valid_weather_context({**weather, "wind_mph": float("nan")}, KICKOFF, NOW))

    def test_sqlite_forecasts_refresh_before_start_then_freeze_and_survive_outages(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        def save(row, when):
            with patch("nfl_model_history.connect", return_value=nullcontext(connection)), patch("nfl_model_history.reconcile_market_results"):
                record_nfl_history(pd.DataFrame([row]), "market", "model", now=datetime.fromisoformat(when.replace("Z", "+00:00")))
        try:
            weather = forecast()
            row = {**ROW, "Weather Context": json.dumps(weather)}
            save(row, NOW)
            newer = {**weather, "captured_at": "2026-12-13T17:01:00.123Z", "temperature_f": 41}
            save({**row, "Weather Context": json.dumps(newer)}, "2026-12-13T17:01:00.456Z")
            frozen = connection.execute("SELECT weather_context FROM nfl_model_history").fetchone()[0]
            self.assertEqual(decode_weather(frozen)["temperature_f"], 41)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM nfl_weather_observations").fetchone()[0], 2)
            save({**row, "Weather Context": None}, "2026-12-13T17:02Z")
            outage = {**weather, "status": "Unavailable", "captured_at": "2026-12-13T17:03Z"}
            save({**row, "Weather Context": json.dumps(outage)}, "2026-12-13T17:03Z")
            self.assertEqual(connection.execute("SELECT weather_context FROM nfl_model_history").fetchone()[0], frozen)
            save({**row, "Status": "In Progress"}, "2026-12-13T19:00Z")
            save(row, "2026-12-13T19:05Z")
            self.assertEqual(connection.execute("SELECT weather_context FROM nfl_model_history").fetchone()[0], frozen)
            save({**row, "Game ID": "late"}, "2026-12-13T19:05Z")
            self.assertIsNone(connection.execute("SELECT weather_context FROM nfl_model_history WHERE game_id='late'").fetchone()[0])
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM nfl_weather_observations").fetchone()[0], 2)
        finally:
            connection.close()

    def test_weather_expander_reads_only_stored_context(self):
        from streamlit.testing.v1 import AppTest
        tree = ast.parse(Path("app.py").read_text(encoding="utf-8-sig"))
        function = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "render_nfl_weather")
        source = "import streamlit as st\nimport pandas as pd\nfrom nfl_weather import decode_weather\nformat_snapshot_time=str\n"
        source += ast.unparse(function)
        source += "\nrender_nfl_weather(" + repr({**ROW, "Weather Context": json.dumps(forecast())}) + ")"
        with patch("nfl_weather.requests.get", side_effect=AssertionError("UI must not fetch weather")):
            rendered = AppTest.from_string(source).run()
        self.assertFalse(rendered.exception)
        text = "\n".join(item.value for item in rendered.markdown)
        self.assertIn("20 mph", text)
        self.assertIn("60 %", text)
        self.assertIn("No model adjustment", " ".join(c.value for c in rendered.caption))


if __name__ == "__main__":
    unittest.main()
