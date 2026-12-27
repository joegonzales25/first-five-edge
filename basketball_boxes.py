"""Snapshot-only ESPN team box scores and forward basketball challengers."""
from concurrent.futures import ThreadPoolExecutor
import importlib
import json

import pandas as pd
import requests

from cfb_market import SPORT_PATHS, number
from challenger_totals import SETTINGS, fit_total_ratings, history_before, rows

SPREAD = "0.3.0-box-spread-test"
TOTAL = "0.3.0-box-total-test"
MATURITY = (("A", 20, 10), ("B", 12, 6), ("C", 6, 3), ("D", 3, 2))


def maturity(games, opponents):
    return next((grade for grade, minimum, distinct in MATURITY
                 if games >= minimum and opponents >= distinct), None)


def stored_maturity(calculation):
    try:
        data = json.loads(calculation) if isinstance(calculation, str) else calculation
    except ValueError:
        return None
    grade = data.get("maturity") if isinstance(data, dict) else None
    return grade if grade in ("A", "B", "C", "D") else None


# regulation periods, minutes, home court, rest points per day
PARAMS = {"NBA": (4, 48, 2.2, .45), "CBB": (2, 40, 2.8, .18), "WNBA": (4, 40, 2., .30)}
BATCH = 40


def parse_box(data, game, sport):
    header = data["header"]
    contest = header["competitions"][0]
    if str(header["id"]) != str(game["game_id"]) or not contest["status"]["type"]["completed"]:
        raise ValueError("Not the requested final")
    periods, minutes, _, _ = PARAMS[sport]
    teams = {t["homeAway"]: t for t in data["boxscore"]["teams"]}
    result = {}
    for competitor in contest["competitors"]:
        side = competitor["homeAway"]
        team = teams[side]
        points = int(competitor["score"])
        if (team["team"]["id"] != competitor["team"]["id"] or points != game[side + "_score"]
                or len(competitor["linescores"]) < periods):
            raise ValueError("Inconsistent final")
        stats = {s["name"]: s["displayValue"] for s in team["statistics"]}
        fg, fga = map(int, stats["fieldGoalsMade-fieldGoalsAttempted"].split("-"))
        three, attempts = map(int, stats["threePointFieldGoalsMade-threePointFieldGoalsAttempted"].split("-"))
        ft, fta = map(int, stats["freeThrowsMade-freeThrowsAttempted"].split("-"))
        orb, drb = int(stats["offensiveRebounds"]), int(stats["defensiveRebounds"])
        tov = int(stats.get("totalTurnovers", stats.get("turnovers")))
        if (not 0 <= three <= fg <= fga or not three <= attempts <= fga or not 0 <= ft <= fta
                or min(orb, drb, tov) < 0 or fga <= 0 or 2 * fg + three + ft != points):
            raise ValueError("Invalid statistics")
        result[side] = dict(points=points, fg=fg, fga=fga, three=three, attempts=attempts,
                            ft=ft, fta=fta, orb=orb, drb=drb, tov=tov,
                            minutes=minutes + 5 * (len(competitor["linescores"]) - periods))
    if result["away"]["minutes"] != result["home"]["minutes"]:
        raise ValueError("Mismatched periods")
    return result


def fetch_box(game, sport):
    try:
        response = requests.get(f"https://site.api.espn.com/apis/site/v2/sports/{SPORT_PATHS[sport]}/summary",
                                params={"event": game["game_id"]}, timeout=5)
        response.raise_for_status()
        return parse_box(response.json(), game, sport)
    except (requests.RequestException, ValueError, TypeError, KeyError, IndexError, AttributeError):
        return None


def collect(connection, sport, season, history):
    connection.execute("""CREATE TABLE IF NOT EXISTS basketball_boxes (
        sport TEXT, season INTEGER, game_id TEXT, payload TEXT, checked_at TEXT,
        PRIMARY KEY(sport, season, game_id))""")
    saved = rows(connection.execute("""SELECT game_id,payload,checked_at FROM basketball_boxes
        WHERE sport=? AND season=?""", (sport, season)))
    now = pd.Timestamp.now(tz="UTC")
    boxes = {r["game_id"]: json.loads(r["payload"]) for r in saved if r["payload"]}
    retry = {r["game_id"] for r in saved if now - pd.Timestamp(r["checked_at"]) < pd.Timedelta(days=1)}
    pending = []
    for game in history.iloc[::-1].to_dict("records"):
        key = str(game["game_id"])
        if key in boxes and any(boxes[key][s]["points"] != game[s + "_score"] for s in ("home", "away")):
            del boxes[key]
            retry.discard(key)
        if key not in boxes and key not in retry:
            pending.append(game)
    batch = pending[:BATCH]
    with ThreadPoolExecutor(max_workers=4) as pool:
        fetched = list(pool.map(lambda game: fetch_box(game, sport), batch))
    # One write per game, including a retry timestamp for unavailable summaries.
    if batch:
        values = []
        for game, box in zip(batch, fetched):
            key = str(game["game_id"])
            if box:
                boxes[key] = box
            values.extend((sport, season, key, json.dumps(box) if box else None, now.isoformat()))
        placeholders = ",".join(["(?,?,?,?,?)"] * len(batch))
        connection.execute(f"""INSERT INTO basketball_boxes VALUES {placeholders}
            ON CONFLICT(sport,season,game_id) DO UPDATE SET
            payload=excluded.payload, checked_at=excluded.checked_at""", tuple(values))
        connection.commit()
    print(f"{sport} boxes: {len(boxes)} cached, {len(batch)} requested, {fetched.count(None)} unavailable")
    return boxes


def metrics(box, sport):
    a, h = box["away"], box["home"]
    possessions = sum(t["fga"] + .44*t["fta"] - t["orb"] + t["tov"] for t in (a, h)) / 2
    if possessions <= 0 or min(a["orb"] + h["drb"], h["orb"] + a["drb"]) <= 0:
        return None
    pace = possessions * PARAMS[sport][1] / a["minutes"]

    def rates(t, other):
        return dict(eff=100*t["points"]/possessions, pace=pace, efg=(t["fg"]+.5*t["three"])/t["fga"],
                    turnovers=t["tov"]/possessions, rebounds=t["orb"]/(t["orb"]+other["drb"]),
                    free_throws=t["fta"]/t["fga"])
    return rates(a, h), rates(h, a)


def ratings(history, boxes, sport):
    samples, games = [], []
    court = PARAMS[sport][2]
    for game in history.to_dict("records"):
        box = boxes.get(str(game["game_id"]))
        pair = metrics(box, sport) if box else None
        if not pair:
            continue
        a, h = pair
        for side, own, opp in (("away", a, h), ("home", h, a)):
            samples.append({"team": game[side + "_team"], **own,
                            **{"allowed_" + k: v for k, v in opp.items()}})
        # Remove home court before rating; restore it only at non-neutral sites.
        adjust = 0 if game.get("neutral_site") else court * 50 / a["pace"]
        games.append({**game, "away_score": a["eff"] + adjust, "home_score": h["eff"] - adjust})
    if not games:
        return {}
    frame = pd.DataFrame(samples)
    league = frame.mean(numeric_only=True)
    means = frame.groupby("team").mean(numeric_only=True)
    ridge = SETTINGS[sport]["ridge"]
    offense, defense, counts, opponents, _ = fit_total_ratings(pd.DataFrame(games), ridge)
    profiles = {}
    for team, n in counts.items():
        grade = maturity(n, len(opponents[team]))
        if not grade:
            continue
        profile = (league + (means.loc[team] - league) * n / (n + ridge)).to_dict()
        profile.update(offense=float(offense[team]), defense=float(defense[team]), games=n,
                       opponents=len(opponents[team]), maturity=grade)
        profiles[team] = profile
    return profiles, league.to_dict(), len(games)


def forecast(row, fit, sport, day):
    if not fit:
        return {}
    profiles, league, count = fit
    a, h = profiles.get(row["Away"]), profiles.get(row["Home"])
    if not a or not h:
        return {}
    pace = (a["pace"] + h["pace"]) / 2
    # Small matchup correction in points/100; efficiency already captures most of these effects.
    def expected(team, opponent):
        corrections = {name: weight * (team[k] + opponent["allowed_"+k] - 2*league[k])
                       for name, k, weight in (("Shooting", "efg", 20), ("Turnovers", "turnovers", -12),
                                               ("Rebounds", "rebounds", 6), ("Free throws", "free_throws", 4))}
        adjustment = sum(corrections.values())
        effects = {"League": league["eff"], "Offense": team["offense"], "Defense": opponent["defense"],
                   **corrections}
        points = (league["eff"] + team["offense"] + opponent["defense"] + adjustment) * pace / 100
        return points, {name: value * pace / 100 for name, value in effects.items()}

    (away, away_effects), (home, home_effects) = expected(a, h), expected(h, a)
    _, _, court, rest = PARAMS[sport]
    venue = 0 if row.get("Neutral Site") else court
    rest_delta = rest * max(-3, min(3, number(row.get("Rest Edge")) or 0))
    margin = round(home - away + venue + rest_delta, 2)
    total = round(home + away, 2)
    if not margin or abs(margin) >= total:
        return {}
    winner = row["Home"] if margin > 0 else row["Away"]
    grade = max(a["maturity"], h["maturity"])
    calculation = json.dumps(dict(inputs="Opponent-adjusted box scores and rest", training_before_et=str(day),
        maturity=grade, tracking_only=grade == "D",
        training_games=count, away_games=a["games"], home_games=h["games"], away=a, home=h,
        away_points=away, home_points=home,
        game_effects={**{key: home_effects[key] - value for key, value in away_effects.items()},
                      "Venue": venue, "Rest": rest_delta},
        total_effects={key: home_effects[key] + value for key, value in away_effects.items()},
        pace=pace, home_court=venue, rest_adjustment=rest_delta, margin=margin, winner=winner,
        spread_version=SPREAD, version=TOTAL), allow_nan=False)
    return {"Challenger Model Version": SPREAD, "Challenger Status": "Tracked", "Challenger Maturity": grade,
            "Challenger Model Margin": margin, "Challenger Predicted Winner": winner,
            "Challenger Confidence": "Uncalibrated", "Challenger Side Edge": f"{winner} Edge",
            "Challenger Calculation": calculation, "Challenger Total Calculation": calculation,
            "Challenger Total Version": TOTAL, "Challenger Total Status": "Tracked",
            "Challenger Total Projection": total}


def enhance(slate, games, sport, day):
    if slate.empty or day != pd.Timestamp.now(tz="America/New_York").date():
        return slate
    try:
        season = int(slate.iloc[0]["Season"])
        history = history_before(games, day, season)
        connection = importlib.import_module(sport.lower() + "_model_history").connect()
        try:
            boxes = collect(connection, sport, season, history)
        finally:
            connection.close()
        fit = ratings(history, boxes, sport)
        result = slate.copy()
        tracked = 0
        for index, row in slate.iterrows():
            if str(row.get("Status")).lower() not in {"scheduled", "pre-game", "preview"}:
                continue
            prediction = forecast(row, fit, sport, day)
            if prediction:
                tracked += 1
                for field, value in prediction.items():
                    result.at[index, field] = value
        print(f"{sport} advanced forecasts: {tracked}/{len(slate)}")
        return result
    except Exception as exc:
        # An optional source outage must not interrupt baseline settlement.
        print(f"::warning::{sport} box challenger unavailable ({type(exc).__name__})")
        return slate
