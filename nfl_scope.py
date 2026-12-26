"""NFL schedule labels shared by snapshots, game cards and reports."""

ROUNDS = {"WC": "Wild Card", "DIV": "Divisional", "CON": "Conference Championship", "SB": "Super Bowl"}
TYPES = ("REG", *ROUNDS)
FILTERS = ["All", "Regular Season", "Postseason", *ROUNDS.values(), "Unknown"]


def scope(row):
    kind = row.get("game_type")
    if kind in ROUNDS:
        return ROUNDS[kind]
    if kind == "REG":
        return "Regular Season"
    for key in ("game_scope", "Game Scope"):
        label = row.get(key)
        if label in FILTERS[1:-1]:
            return label
    # Legacy snapshots predate scope storage and only tracked regular season.
    try:
        week = int(row.get("week", row.get("Week")))
    except (TypeError, ValueError):
        return "Unknown"
    return "Regular Season" if 1 <= week <= 18 else "Unknown"


def matches(label, selection):
    return selection == "All" or label == selection or (
        selection == "Postseason" and label in ROUNDS.values())


def eligible(games):
    if "game_type" not in games:
        return games
    valid = games.game_type.isin(TYPES)
    for field in ("away_team", "home_team"):
        team = games[field].fillna("").str.strip().str.upper()
        valid &= ~team.isin(["", "TBD", "TBA", "AFC", "NFC"])
    return games.loc[valid & games.away_team.ne(games.home_team)].copy()
