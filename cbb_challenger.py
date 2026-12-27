"""Forward-test CBB spread challenger; independent of baseline and market prices."""

import json
from collections import Counter
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

VERSION = "0.1.0-adjusted-test"
RIDGE = 8.0
MARGIN_LIMIT = 35.0
HOME_COURT = 2.8
REST_WEIGHT = 0.18
MIN_GAMES = 5


def finite(value, default=0.0):
    try:
        number = float(value)
        return number if np.isfinite(number) else default
    except (TypeError, ValueError):
        return default


def attach_challenger(slate, games, target_date):
    if slate.empty:
        return slate
    day = pd.Timestamp(target_date).date()
    dates = pd.to_datetime(games["game_date_dt"], utc=True)
    history = games.loc[
        games["completed"].eq(True)
        & games["away_score"].notna() & games["home_score"].notna()
        & dates.dt.tz_convert(ZoneInfo("America/New_York")).dt.date.lt(day)
    ].drop_duplicates("game_id")
    teams = sorted(set(history["away_team"]) | set(history["home_team"]))
    indexes = {team: i for i, team in enumerate(teams)}
    matrix = np.eye(len(teams)) * RIDGE
    vector = np.zeros(len(teams))
    counts = Counter()
    opponents = {team: set() for team in teams}
    # Joint ridge ratings account for opponents while shrinking sparse schedules.
    for _, game in history.iterrows():
        away, home = game["away_team"], game["home_team"]
        a, h = indexes[away], indexes[home]
        court = 0.0 if bool(game.get("neutral_site", False)) else HOME_COURT
        rest = np.clip(finite(game.get("home_rest")) - finite(game.get("away_rest")), -3, 3)
        margin = np.clip(float(game["home_score"]) - float(game["away_score"]), -MARGIN_LIMIT, MARGIN_LIMIT)
        target = margin - court - rest * REST_WEIGHT
        matrix[h, h] += 1
        matrix[a, a] += 1
        matrix[h, a] -= 1
        matrix[a, h] -= 1
        vector[h] += target
        vector[a] -= target
        counts.update([away, home])
        opponents[away].add(home)
        opponents[home].add(away)
    ratings = dict(zip(teams, np.linalg.solve(matrix, vector))) if teams else {}
    rows = []
    for _, row in slate.iterrows():
        away, home = row["Away"], row["Home"]
        enough = min(counts[away], counts[home]) >= MIN_GAMES
        enough = enough and min(len(opponents.get(away, ())), len(opponents.get(home, ()))) >= 3
        rest = float(np.clip(finite(row.get("Rest Edge")), -3, 3))
        court = 0.0 if bool(row.get("Neutral Site", False)) else HOME_COURT
        margin = ratings.get(home, 0.0) - ratings.get(away, 0.0) + court + rest * REST_WEIGHT
        prior = min(counts[away], counts[home])
        confidence = "Pass"
        if enough:
            for label, threshold, minimum in [("A", 10, 12), ("B", 7.5, 8), ("C", 5.5, 5)]:
                if abs(margin) >= threshold and prior >= minimum:
                    confidence = label
                    break
        if bool(row.get("Neutral Site", False)) and confidence == "A":
            confidence = "B"
        winner = home if margin > 0 else away
        calculation = {
            "version": VERSION, "training_before_et": day.isoformat(),
            "training_games": len(history), "ridge": RIDGE,
            "observed_margin_limit": MARGIN_LIMIT, "home_court": court,
            "rest_days_capped": rest, "rest_weight": REST_WEIGHT,
            "rating_gap": ratings.get(home, 0.0) - ratings.get(away, 0.0),
            "rest_adjustment": rest * REST_WEIGHT,
            "away_rating": ratings.get(away, 0.0), "home_rating": ratings.get(home, 0.0),
            "away_games": counts[away], "home_games": counts[home],
            "away_opponents": len(opponents.get(away, ())),
            "home_opponents": len(opponents.get(home, ())),
        }
        rows.append({
            "Challenger Model Version": VERSION,
            "Challenger Status": "Tracked" if enough else "Insufficient history",
            "Challenger Model Margin": round(margin, 2) if enough else None,
            "Challenger Confidence": confidence,
            "Challenger Predicted Winner": winner if enough else None,
            "Challenger Side Edge": f"{winner} Edge" if confidence != "Pass" else "Pass",
            "Challenger Calculation": json.dumps(calculation, allow_nan=False, sort_keys=True),
        })
    return pd.concat([slate.reset_index(drop=True), pd.DataFrame(rows)], axis=1)
