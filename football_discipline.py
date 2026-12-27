"""Descriptive team discipline from prior completed games, never a model input."""
from cfb_market import number


def count(value):
    n = number(value)
    return int(n) if not isinstance(value, bool) and n is not None and n >= 0 and n.is_integer() else None


def game_penalties(own, opponent, *, nfl):
    def plays(team):
        # College rushing attempts already include sacks.
        fields = ("attempts", "carries", "sacks_suffered") if nfl else ("attempts", "carries")
        values = [count(team.get(k)) for k in fields]
        return sum(values) if None not in values and sum(values) else None

    offense, defense = plays(own), plays(opponent)
    return {
        "penalties": count(own.get("penalties")), "penalty_yards": count(own.get("penalty_yards")),
        "opponent_penalties": count(opponent.get("penalties")),
        "opponent_penalty_yards": count(opponent.get("penalty_yards")),
        "scrimmage_plays": offense + defense if offense and defense else None,
    }


def discipline(rows, recent):
    def available(games):
        return [r for r in games if r["penalties"] is not None and r["penalty_yards"] is not None]

    def average(games, key, opponent=False):
        if not games:
            return None
        return round(sum(r[key] - (r["opponent_" + key] if opponent else 0) for r in games) / len(games), 2)

    season, last = available(rows), available(recent)
    paired = [r for r in season if None not in (r["opponent_penalties"], r["opponent_penalty_yards"])]
    paced = [r for r in season if r["scrimmage_plays"]]
    return {
        "games": len(season), "eligible": len(rows), "paired_games": len(paired),
        "penalties": average(season, "penalties"), "yards": average(season, "penalty_yards"),
        "net_penalties": average(paired, "penalties", True), "net_yards": average(paired, "penalty_yards", True),
        "last_games": len(last), "last_penalties": average(last, "penalties"),
        "last_yards": average(last, "penalty_yards"), "pace_games": len(paced),
        "per_100": (round(100 * sum(r["penalties"] for r in paced) /
                          sum(r["scrimmage_plays"] for r in paced), 2) if paced else None),
    }
