import unittest

from nfl_maturity import COUNTS, matchup, spread_grade, total_grade


class NFLMaturityTests(unittest.TestCase):
    def test_spread_floors_per_unit(self):
        for grade, games, opponents, plays, early, drops in (
            ("A", 5, 4, 250, 150, 130), ("B", 4, 3, 190, 110, 100),
            ("C", 3, 3, 130, 75, 65), ("D", 2, 2, 60, 40, 30),
        ):
            counts = (games, opponents, plays, plays, early, early, drops)
            sample = dict(zip(("away_" + key for key in COUNTS), counts))
            self.assertEqual(spread_grade(sample, "away"), grade)
            for key, value in sample.items():
                self.assertNotEqual(spread_grade({**sample, key: value - 1}, "away"), grade)

    def test_totals_and_weaker_team(self):
        for grade, games, opponents in (("A", 10, 8), ("B", 7, 5), ("C", 4, 3), ("D", 2, 2)):
            self.assertEqual(total_grade(games, opponents), grade)
            self.assertNotEqual(total_grade(games, opponents - 1), grade)
            self.assertNotEqual(total_grade(games - 1, opponents), grade)
        self.assertEqual(matchup("D", "A"), "D")
        self.assertEqual(matchup("B", "C"), "C")
        self.assertIsNone(matchup("A", None))
