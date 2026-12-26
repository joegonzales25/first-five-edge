import unittest

from streamlit.testing.v1 import AppTest


class ReportsUiTests(unittest.TestCase):
    def test_empty_archive(self):
        app = AppTest.from_string("""
import reports_ui
reports_ui.archived_reports.clear()
reports_ui.load_archives = lambda: []
reports_ui.render_reports()
""").run()
        self.assertFalse(app.exception)
        self.assertIn("No archived reports yet", app.info[0].value)

    def test_daily_weekly_downloads_and_filters(self):
        app = AppTest.from_string("""
import reports_ui
from daily_reports import build_bundle
from test_daily_reports import record, NOW
bundles = {kind: build_bundle([record()], [{'Sport': 'NFL', 'Read Status': 'OK'}], '2026-12-28', kind, NOW)
           for kind in ('Daily', 'Weekly')}
reports_ui.archived_reports.clear()
reports_ui.archived_bundle.clear()
reports_ui.load_archives = lambda: [{'report_date': '2026-12-28', 'kind': kind} for kind in bundles]
reports_ui.load_archive = lambda day, kind: bundles[kind]
reports_ui.render_reports()
""").run()
        self.assertFalse(app.exception)
        self.assertEqual([tab.label for tab in app.tabs], ["Daily", "Weekly"])
        self.assertEqual(len(app.get("download_button")), 4)
        app.selectbox(key="sport-Daily").select("NFL").run()
        self.assertFalse(app.exception)
        self.assertEqual(app.dataframe[0].value["Sport"].tolist(), ["NFL"])
        app.selectbox(key="nfl-scope-Daily").select("Postseason").run()
        self.assertFalse(app.exception)
        self.assertTrue(any("No tracked records" in note.value for note in app.info))


if __name__ == "__main__":
    unittest.main()
