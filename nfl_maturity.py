"""Regular-season NFL sample grades, independent of projection confidence."""

SPREAD_VERSION = "0.2.0-pbp-test"
TOTAL_VERSION = "0.2.0-totals-test"
# games, unique opponents, plays per unit, early downs per unit, QB dropbacks
SPREAD_LEVELS = (
    ("A", 5, 4, 250, 150, 130),
    ("B", 4, 3, 190, 110, 100),
    ("C", 3, 3, 130, 75, 65),
    ("D", 2, 2, 60, 40, 30),
)
TOTAL_LEVELS = (("A", 10, 8), ("B", 7, 5), ("C", 4, 3), ("D", 2, 2))
COUNTS = ("games", "opponents", "offense", "defense", "early_offense", "early_defense", "dropbacks")
SAMPLE_FIELDS = tuple(f"{side}_{field}" for side in ("away", "home") for field in COUNTS)


def spread_grade(features, side):
    counts = [features.get(f"{side}_{key}") for key in COUNTS]
    if any(value is None or not float(value).is_integer() or value < 0 for value in counts):
        return None
    games, opponents, offense, defense, early_o, early_d, drops = counts
    if games > 5 or opponents > games or early_o > offense or early_d > defense or drops > offense:
        return None
    for grade, n, unique, plays, early, qb in SPREAD_LEVELS:
        if (games >= n and opponents >= unique and min(offense, defense) >= plays
                and min(early_o, early_d) >= early and drops >= qb):
            return grade
    return None


def total_grade(games, opponents):
    return next((grade for grade, n, unique in TOTAL_LEVELS if games >= n and opponents >= unique), None)


def matchup(away, home):
    return max(away, home) if away and home else None
