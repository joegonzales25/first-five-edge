"""Forward-only CFB margin model. Positive margins favor the listed home team."""

from collections import defaultdict
import json

import numpy as np
import pandas as pd

from challenger_totals import history_before


VERSION = "0.1.0-cfb-spread-test"
HOME_FIELD = 2.5
RIDGE = 4.0
LIMIT = 35.0
LEVELS = (("A", 10, 8), ("B", 7, 5), ("C", 4, 3))


def fit(history, stats):
    history = history.loc[history["away_classification"].eq("FBS") & history["home_classification"].eq("FBS")]
    teams = sorted(set(history.away_team) | set(history.home_team))
    index = {team: i for i, team in enumerate(teams)}
    matrix = np.eye(len(teams)) * RIDGE
    vector = np.zeros(len(teams))
    samples = defaultdict(list)
    for game in history.itertuples():
        away, home = game.away_team, game.home_team
        a, h = index[away], index[home]
        field = 0 if game.neutral_site else HOME_FIELD
        target = np.clip(game.home_score - game.away_score, -LIMIT, LIMIT) - field
        # Each result observes rating[home] - rating[away], after venue removal.
        matrix[h, h] += 1
        matrix[a, a] += 1
        matrix[h, a] -= 1
        matrix[a, h] -= 1
        vector[h] += target
        vector[a] -= target
        box = stats.get(str(game.game_id), {})
        left, right = box.get(str(game.away_team_id), {}), box.get(str(game.home_team_id), {})
        samples[away].append((home, left, right))
        samples[home].append((away, right, left))
    ratings = np.linalg.solve(matrix, vector) if teams else []
    return {team: profile(samples[team], float(rating)) for team, rating in zip(teams, ratings)}


def profile(rows, rating):
    opponents = len({r[0] for r in rows})
    grade = next((g for g, games, distinct in LEVELS if len(rows) >= games and opponents >= distinct), None)
    turnovers = []
    made = allowed = faced = drops = boxes = 0
    for _, own, opp in rows:
        if None not in (own.get("turnovers"), opp.get("turnovers")):
            turnovers.append(opp["turnovers"] - own["turnovers"])
        if all(team.get(key) is not None and team[key] >= 0
               for team in (own, opp) for key in ("attempts", "sacks")):
            made += own["sacks"]
            allowed += opp["sacks"]
            faced += opp["attempts"] + own["sacks"]
            drops += own["attempts"] + opp["sacks"]
            boxes += 1
    return {"rating": rating, "games": len(rows), "opponents": opponents, "maturity": grade,
            "turnover_games": len(turnovers), "sack_games": boxes,
            "sacks_forced": made / faced if boxes >= 4 and faced else None,
            "sacks_allowed": allowed / drops if boxes >= 4 and drops else None,
            "turnover_margin": sum(turnovers) / len(turnovers) if len(turnovers) >= 4 else None,
            "net_sack_rate": made / faced - allowed / drops if boxes >= 4 and faced and drops else None}


def project(row, profiles, day):
    away, home = profiles.get(row["Away"]), profiles.get(row["Home"])
    if not all(team and team["maturity"] for team in (away, home)):
        return None

    def adjustment(key, weight):
        if home[key] is None or away[key] is None:
            return None
        return float(np.clip((home[key] - away[key]) * weight, -1, 1))

    field = 0 if row["Neutral Site"] else HOME_FIELD
    sacks = adjustment("net_sack_rate", 10)
    turnovers = adjustment("turnover_margin", 0.5)
    margin = round(home["rating"] - away["rating"] + field + (sacks or 0) + (turnovers or 0), 2)
    if not margin:
        return None
    return {"spread_version": VERSION, "training_before_et": day.isoformat(),
            "ridge": RIDGE, "margin_limit": LIMIT, "away": away, "home": home,
            "maturity": max(away["maturity"], home["maturity"]), "home_field": field,
            "sack_adjustment": sacks, "turnover_adjustment": turnovers,
            "rating_gap": home["rating"] - away["rating"],
            "margin": margin, "winner": row["Home"] if margin > 0 else row["Away"]}


def attach_spreads(result, pending, eligible, stats, season):
    """Store separate factors alongside the existing immutable pregame forecast."""
    if eligible.empty or not {"away_classification", "home_classification"} <= set(eligible):
        return
    fits = {}
    for index, row in pending.iterrows():
        if (row.get("Challenger Total Status") != "Tracked" or row.get("Snapshot Status") == "Locked"
                or row.get("FBS vs FCS") or pd.isna(row.get("Neutral Site"))):
            continue
        day = pd.to_datetime(row["Scheduled Kickoff"], utc=True).tz_convert("America/New_York").date()
        if day not in fits:
            fits[day] = fit(history_before(eligible, day, season), stats)
        side = project(row, fits[day], day)
        if side:
            calculation = json.loads(row["Challenger Total Calculation"])
            calculation["spread"] = side
            result.at[index, "Challenger Total Calculation"] = json.dumps(calculation, allow_nan=False)
