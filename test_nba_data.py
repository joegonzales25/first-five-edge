import os
import tempfile
import unittest
from datetime import date
from unittest.mock import patch

import requests

from nba_data import fetch_nba_scoreboard
from test_wnba_data import response


class NbaScoreboardTests(unittest.TestCase):
    @patch("nba_data.requests.get")
    def test_daily_requests_and_deduplication(self, get):
        get.return_value = response(events=[{"id": "1"}])
        data = fetch_nba_scoreboard(date(2026, 10, 1), date(2026, 10, 3), limit=123)
        dates = [c.kwargs["params"]["dates"] for c in get.call_args_list]
        self.assertCountEqual(dates, ["20261001", "20261002", "20261003"])
        self.assertTrue(all(c.kwargs["params"]["limit"] == 123 for c in get.call_args_list))
        self.assertEqual(data, {"events": [{"id": "1"}]})

    @patch("nba_data.requests.get")
    def test_only_old_completed_days_are_cached(self, get):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, NBA_SCOREBOARD_CACHE=folder):
            for day, final in [(date(2020, 1, 1), True), (date(2020, 1, 2), False), (date.today(), True)]:
                get.reset_mock()
                get.return_value = response(events=[{"id": "1", "status": {"type": {"completed": final}}}])
                self.assertEqual(fetch_nba_scoreboard(day, day), fetch_nba_scoreboard(day, day))
                self.assertEqual(get.call_count, 1 if final and day < date.today() else 2)

    def test_snapshot_reuses_season_for_settlement(self):
        import snapshot_nba_slate as job
        dates = [date(2026, 12, 24), date(2026, 12, 23)]
        with patch.object(job, "parse_args"), patch.object(job, "slate_dates_for_args", return_value=dates), \
                patch.object(job, "load_nba_current_season") as fetch, patch.object(job, "record_slate_date") as record:
            job.main()
            fetch.assert_called_once_with(today=dates[0], days_ahead=1)
            self.assertEqual([c.args[0] for c in record.call_args_list], dates)

    @patch("nba_data.requests.get")
    def test_failed_daily_request_propagates(self, get):
        get.return_value = response(400)
        with self.assertRaises(requests.HTTPError):
            fetch_nba_scoreboard(date(2026, 11, 14), date(2026, 11, 15))

    @patch("nba_data.requests.get")
    def test_other_http_errors_propagate(self, get):
        for status in [401, 429, 503]:
            get.reset_mock()
            get.return_value = response(status)
            with self.assertRaises(requests.HTTPError):
                fetch_nba_scoreboard(date(2026, 11, 14), date(2026, 11, 14))
            self.assertEqual(get.call_count, 1)

    @patch("nba_data.requests.get")
    def test_single_day_empty_response(self, get):
        get.return_value = response()
        self.assertEqual(fetch_nba_scoreboard(date(2026, 11, 15), date(2026, 11, 15)),
                         {"events": []})
        self.assertEqual(get.call_args.kwargs["params"]["dates"], "20261115")

    @patch("nba_data.requests.get")
    def test_malformed_payload_and_missing_id_fail(self, get):
        for payload in [{}, {"events": None}, {"events": [{}]}]:
            get.return_value = response()
            get.return_value.json.return_value = payload
            with self.assertRaises(ValueError):
                fetch_nba_scoreboard(date(2026, 11, 15), date(2026, 11, 15))


if __name__ == "__main__":
    unittest.main()
