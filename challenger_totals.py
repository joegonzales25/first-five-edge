"""Experimental, score-only opponent-adjusted totals with forward-only storage."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json

import numpy as np
import pandas as pd

from cfb_market import decode_context, number
import nfl_maturity
import nfl_scope


VERSION = "0.1.0-totals-test"
SETTINGS = {
    "NFL": {"minimum_games": 2, "minimum_opponents": 2, "ridge": 6.0},
    "CFB": {"minimum_games": 4, "ridge": 8.0},
    "NBA": {"minimum_games": 6, "ridge": 12.0},
    "CBB": {"minimum_games": 6, "ridge": 10.0},
    "WNBA": {"minimum_games": 6, "ridge": 8.0},
}


def score(value):
    value = None if isinstance(value, bool) else number(value)
    return value if value is not None and value >= 0 and value.is_integer() else None


def history_before(games, day, season):
    history = games.copy()
    date_column = "game_date_dt" if "game_date_dt" in history else "gameday_dt"
    if date_column not in history:
        return history.iloc[:0]
    dates = pd.to_datetime(history[date_column], utc=True, errors="coerce")
    days = dates.dt.date if date_column == "gameday_dt" else dates.dt.tz_convert("America/New_York").dt.date
    mask = days.lt(day)
    if "completed" in history:
        mask &= history["completed"].eq(True)
    elif "game_type" not in history:
        return history.iloc[:0]
    if "season" in history and season is not None:
        mask &= pd.to_numeric(history["season"], errors="coerce").eq(float(season))
    if "game_type" in history:
        mask &= history["game_type"].isin(["REG", "POST", "WC", "DIV", "CON", "SB"])
    for field in ("away_score", "home_score"):
        history[field] = history[field].map(score)
        mask &= history[field].notna()
    mask &= history["away_team"].notna() & history["home_team"].notna()
    history = history.loc[mask].sort_values([date_column, "game_id"]).drop_duplicates("game_id", keep="first")
    return history


def fit_total_ratings(history, ridge):
    teams = sorted(set(history["away_team"]) | set(history["home_team"]))
    indexes = {team: i for i, team in enumerate(teams)}
    size = len(teams)
    if not size:
        return {}, {}, {}, {}, None
    a = history["away_team"].map(indexes).to_numpy(dtype=int)
    h = history["home_team"].map(indexes).to_numpy(dtype=int)
    away_points = history["away_score"].to_numpy(dtype=float)
    home_points = history["home_score"].to_numpy(dtype=float)
    away_mean, home_mean = float(away_points.mean()), float(home_points.mean())
    # Each score has an offensive team coefficient and an opposing defensive
    # coefficient. Ridge shrinkage keeps small/disconnected schedules anchored.
    offense = np.concatenate((a, h))
    defense = np.concatenate((h, a)) + size
    target = np.concatenate((away_points - away_mean, home_points - home_mean))
    matrix = np.eye(size * 2) * ridge
    vector = np.zeros(size * 2)
    np.add.at(matrix, (offense, offense), 1)
    np.add.at(matrix, (defense, defense), 1)
    np.add.at(matrix, (offense, defense), 1)
    np.add.at(matrix, (defense, offense), 1)
    np.add.at(vector, offense, target)
    np.add.at(vector, defense, target)
    coefficients = np.linalg.solve(matrix, vector)
    counts = Counter(history["away_team"]) + Counter(history["home_team"])
    opponents = {team: set() for team in teams}
    for away, home in zip(history["away_team"], history["home_team"]):
        opponents[away].add(home)
        opponents[home].add(away)
    return (dict(zip(teams, coefficients[:size])), dict(zip(teams, coefficients[size:])),
            counts, opponents, (away_mean, home_mean))


def attach_total_challenger(slate, games, sport):
    if slate.empty:
        return slate
    settings = SETTINGS[sport]
    version = nfl_maturity.TOTAL_VERSION if sport == "NFL" else VERSION
    minimum_opponents = settings.get("minimum_opponents", 3)
    fits = {}
    predictions = []
    for _, row in slate.iterrows():
        kickoff = pd.to_datetime(row.get("Scheduled Kickoff", row.get("Sort Date")), utc=True, errors="coerce")
        day = kickoff.tz_convert("America/New_York").date() if pd.notna(kickoff) else None
        season = row.get("Season")
        season = int(season) if number(season) is not None else None
        scope = nfl_scope.scope(row) if sport == "NFL" else row.get("Game Scope")
        playoff = sport == "NFL" and scope in nfl_scope.ROUNDS.values()
        key = (day, season, playoff)
        ready = day is not None and season is not None
        if ready and key not in fits:
            history = history_before(games, day, season)
            if sport == "NFL" and "game_type" in history:
                history = history[history.game_type.isin(nfl_scope.TYPES if playoff else ["REG"])]
            fits[key] = (history, fit_total_ratings(history, settings["ridge"]))
        projection = None
        status = "Insufficient history"
        raw_scope = scope
        scope = raw_scope if isinstance(raw_scope, str) and raw_scope.strip() else "Unknown"
        calculation = {"version": version, "sport": sport, "inputs": "Historical final scores only",
                       "minimum_team_games": settings["minimum_games"], "minimum_opponents": minimum_opponents,
                       "ridge": settings["ridge"], "training_before_et": str(day), "confidence": "Uncalibrated",
                       "game_scope": scope}
        if ready:
            history, (offense, defense, counts, opponents, means) = fits[key]
            away, home = row["Away"], row["Home"]
            calculation.update(training_games=len(history), away_games=counts.get(away, 0),
                               home_games=counts.get(home, 0), away_opponents=len(opponents.get(away, ())),
                               home_opponents=len(opponents.get(home, ())))
            enough = (means is not None and min(counts.get(away, 0), counts.get(home, 0)) >= settings["minimum_games"]
                      and min(len(opponents.get(away, ())), len(opponents.get(home, ()))) >= minimum_opponents)
            if sport == "NFL" and enough:
                for side in ("away", "home"):
                    calculation[f"{side}_maturity"] = nfl_maturity.total_grade(
                        calculation[f"{side}_games"], calculation[f"{side}_opponents"])
                calculation["maturity"] = nfl_maturity.matchup(
                    calculation["away_maturity"], calculation["home_maturity"])
            if enough:
                away_points = means[0] + offense[away] + defense[home]
                home_points = means[1] + offense[home] + defense[away]
                projection = round(float(away_points + home_points), 2)
                status = "Tracked" if projection > 0 and min(away_points, home_points) >= 0 else "Invalid projection"
                projection = projection if status == "Tracked" else None
                calculation.update(league_away_points=means[0], league_home_points=means[1],
                                   away_offense=offense[away], away_opponent_defense=defense[home],
                                   home_offense=offense[home], home_opponent_defense=defense[away],
                                   projected_away_points=away_points, projected_home_points=home_points)
        predictions.append({"Challenger Total Version": version, "Challenger Total Status": status,
                            "Challenger Total Projection": projection,
                            "Challenger Total Calculation": json.dumps(calculation, allow_nan=False, sort_keys=True)})
    result = slate.copy()
    for field in predictions[0]:
        result[field] = [prediction[field] for prediction in predictions]
    return result


def rows(cursor):
    columns = [field[0] for field in cursor.description]
    return [dict(row) if hasattr(row, "keys") else dict(zip(columns, row)) for row in cursor.fetchall()]


def init_total_db(connection):
    connection.execute("""CREATE TABLE IF NOT EXISTS challenger_total_predictions (
        sport TEXT NOT NULL, game_id TEXT NOT NULL, model_version TEXT NOT NULL,
        market_version TEXT NOT NULL, total_version TEXT NOT NULL, slate_date TEXT,
        game TEXT, away_team TEXT, home_team TEXT, scheduled_kickoff TEXT,
        projected_total REAL NOT NULL, calculation TEXT NOT NULL, created_at TEXT NOT NULL,
        snapshot_status TEXT NOT NULL, status TEXT, away_score REAL, home_score REAL,
        PRIMARY KEY (sport, game_id, model_version, market_version, total_version))""")
    connection.execute("""CREATE INDEX IF NOT EXISTS open_totals ON challenger_total_predictions(sport)
        WHERE status!='Final'""")


def load_total_records(connection, sport, model_version=None, market_version=None, slate_date=None, game_ids=None):
    conditions, params = ["sport=?"], [sport]
    if game_ids is not None:
        if not game_ids:
            return []
        conditions.append("game_id IN (" + ",".join("?" for _ in game_ids) + ")")
        params.extend(game_ids)
    if slate_date is not None:
        conditions.append("slate_date=?")
        params.append(str(slate_date))
    for field, value in (("model_version", model_version), ("market_version", market_version)):
        if value is not None:
            conditions.append(f"{field}=?")
            params.append(value)
    try:
        return rows(connection.execute("SELECT * FROM challenger_total_predictions WHERE "
                                       + " AND ".join(conditions), params))
    except Exception as exc:
        if "no such table" in str(exc).lower():
            return []
        raise


def total_market_record(prediction):
    try:
        calculation = json.loads(prediction["calculation"])
    except (ValueError, TypeError):
        calculation = {}
    return {**prediction, "track": "Challenger", "track_version": prediction["total_version"],
            "market_context": json.dumps({"component": "total", "quotes": [], "model_margin": None,
                "projected_total": prediction["projected_total"], "prediction_as_of": prediction["created_at"],
                "calculation": prediction["calculation"], "game_scope": calculation.get("game_scope") or "Unknown"}, allow_nan=False)}


def box_side(stored):
    # CBB already freezes its spread in cbb_model_history.
    if stored.get("sport") not in {"NBA", "WNBA", "CFB"}:
        return {}
    try:
        calc = json.loads(stored.get("calculation") or "{}")
    except (ValueError, TypeError):
        return {}
    if stored["sport"] == "CFB" and isinstance(calc, dict):
        calc = calc.get("spread")
    if (not isinstance(calc, dict) or not calc.get("spread_version")
            or not calc.get("winner") or number(calc.get("margin")) is None):
        return {}
    return {"challenger_model_version": calc["spread_version"], "challenger_status": "Tracked",
            "challenger_model_margin": calc["margin"], "challenger_predicted_winner": calc["winner"],
            "challenger_created_at": stored["created_at"],
            "challenger_calculation": json.dumps(calc) if stored["sport"] == "CFB" else stored["calculation"]}


def record_total_predictions(connection, sport, slate, slate_date, market_version, model_version, now):
    from basketball_boxes import PARAMS, TOTAL
    from market_forward import init_market_db, persist_market_row, reconcile_market_results

    init_total_db(connection)
    init_market_db(connection)
    now = pd.to_datetime(now, utc=True)
    for _, row in slate.iterrows():
        game_id = row.get("Game ID")
        if not game_id:
            continue
        kickoff = pd.to_datetime(row.get("Scheduled Kickoff", row.get("Sort Date")), utc=True, errors="coerce")
        version = TOTAL if sport in PARAMS and row.get("Challenger Total Version") == TOTAL else VERSION
        if sport == "NFL" and row.get("Challenger Total Version") == nfl_maturity.TOTAL_VERSION:
            version = nfl_maturity.TOTAL_VERSION
        key = (sport, str(game_id), model_version, market_version, version)
        prior = []
        if sport in PARAMS or sport == "NFL":
            prior = rows(connection.execute("""SELECT * FROM challenger_total_predictions
                WHERE sport=? AND game_id=? AND model_version=? AND market_version=? LIMIT 1""", key[:4]))
            if prior:
                key = (*key[:4], prior[0]["total_version"])
        open_game = (pd.notna(kickoff) and now < kickoff
                     and str(row.get("Status")).lower() in {"scheduled", "pre-game", "preview"}
                     and str(row.get("Snapshot Status")) != "Locked")
        projection = number(row.get("Challenger Total Projection"))
        if (open_game and row.get("Challenger Total Status") == "Tracked" and projection is not None
                and projection > 0 and row.get("Challenger Total Version") == key[-1]
                and not prior):
            day = slate_date or kickoff.tz_convert("America/New_York").date()
            connection.execute("""INSERT OR IGNORE INTO challenger_total_predictions
                (sport, game_id, model_version, market_version, total_version, slate_date,
                 game, away_team, home_team, scheduled_kickoff, projected_total, calculation,
                 created_at, snapshot_status, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pregame', 'Scheduled')""",
                (*key, str(day), row.get("Game"), row.get("Away"), row.get("Home"), kickoff.isoformat(),
                 projection, row.get("Challenger Total Calculation") or "{}", now.isoformat()))
        existing = prior or rows(connection.execute("""SELECT * FROM challenger_total_predictions
            WHERE sport=? AND game_id=? AND model_version=? AND market_version=? AND total_version=?""", key))
        if not existing:
            continue
        stored = existing[0]
        status = str(row.get("Status")).lower()
        final = status.startswith("final") or status in {"completed early", "game over"}
        if final and score(row.get("Away Score")) is not None and score(row.get("Home Score")) is not None:
            connection.execute("""UPDATE challenger_total_predictions SET status='Final',
                snapshot_status='Locked', away_score=?, home_score=?
                WHERE sport=? AND game_id=? AND model_version=? AND market_version=? AND total_version=?""",
                (score(row.get("Away Score")), score(row.get("Home Score")), *key))
        elif not open_game:
            connection.execute("""UPDATE challenger_total_predictions SET snapshot_status='Locked'
                WHERE sport=? AND game_id=? AND model_version=? AND market_version=? AND total_version=?""", key)
        frozen = {**box_side(stored), "snapshot_status": stored["snapshot_status"], "slate_date": stored["slate_date"],
                  "challenger_total_status": "Tracked", "challenger_total_version": stored["total_version"],
                  "challenger_total_projection": stored["projected_total"],
                  "challenger_total_created_at": stored["created_at"], "challenger_total_calculation": stored["calculation"]}
        # Never pair a new quote with a forecast that was already locked.
        market_row = dict(row)
        if final:
            market_row["Status"] = "Final"
        if stored["status"] == "Final" and not final:
            market_row.update({"Status": "Final", "Away Score": stored["away_score"], "Home Score": stored["home_score"]})
        persist_market_row(connection, sport, market_row, frozen, model_version, market_version, now)
    if sport in {"CFB", "WNBA"}:
        reconcile_market_results(connection, sport, now)
    settle_total_predictions(connection, sport, now)


def settle_total_predictions(connection, sport, now=None):
    # Existing market reconciliation also settles predictions whose game no
    # longer appears on the current slate. No new forecast is created here.
    settled = rows(connection.execute("""SELECT m.* FROM challenger_total_predictions p
        JOIN market_forward_snapshots m ON m.sport=p.sport AND m.game_id=p.game_id
        AND m.model_version=p.model_version AND m.market_version=p.market_version
        AND m.track_version=p.total_version AND m.track='Challenger'
        WHERE p.sport=? AND p.status!='Final' AND m.status='Final'""", (sport,)))
    for item in settled:
        if decode_context(item["market_context"]).get("component") != "total":
            continue
        if score(item["away_score"]) is not None and score(item["home_score"]) is not None:
            connection.execute("""UPDATE challenger_total_predictions SET status='Final', snapshot_status='Locked',
                away_score=?, home_score=? WHERE sport=? AND game_id=? AND model_version=? AND market_version=? AND total_version=?""",
                (item["away_score"], item["home_score"], sport, item["game_id"], item["model_version"], item["market_version"], item["track_version"]))
    # A quote is not required to evaluate score accuracy. ESPN game IDs can
    # settle unpriced forecasts through the existing final-score-only reader.
    # NFL composite schedule IDs are not ESPN IDs; those settle on slate visits.
    from market_forward import fetch_completed_scores
    cutoff = pd.to_datetime(now or datetime.now(timezone.utc), utc=True)
    pending = rows(connection.execute("""SELECT p.* FROM challenger_total_predictions p
        WHERE p.sport=? AND p.status!='Final' AND NOT EXISTS (
            SELECT 1 FROM market_forward_snapshots m WHERE m.sport=p.sport AND m.game_id=p.game_id
            AND m.model_version=p.model_version AND m.market_version=p.market_version
            AND m.track_version=p.total_version)""", (sport,)))
    candidates = []
    for prediction in pending:
        kickoff = pd.to_datetime(prediction["scheduled_kickoff"], utc=True, errors="coerce")
        if pd.isna(kickoff) or kickoff > cutoff:
            continue
        connection.execute("""UPDATE challenger_total_predictions SET snapshot_status='Locked'
            WHERE sport=? AND game_id=? AND model_version=? AND market_version=? AND total_version=?""",
            (sport, prediction["game_id"], prediction["model_version"], prediction["market_version"], prediction["total_version"]))
        if sport != "NFL" and str(prediction["game_id"]).isdigit():
            candidates.append(prediction)
    if candidates:
        def fetch(prediction):
            return prediction, fetch_completed_scores(sport, prediction["game_id"])
        with ThreadPoolExecutor(max_workers=6) as pool:
            for prediction, final in pool.map(fetch, candidates):
                if final and score(final.get("away")) is not None and score(final.get("home")) is not None:
                    connection.execute("""UPDATE challenger_total_predictions SET status='Final',
                        away_score=?, home_score=? WHERE sport=? AND game_id=? AND model_version=?
                        AND market_version=? AND total_version=?""",
                        (final["away"], final["home"], sport, prediction["game_id"], prediction["model_version"],
                         prediction["market_version"], prediction["total_version"]))


def totals_evaluation(records):
    """Out-of-sample score errors from forecasts actually saved before play."""
    from basketball_boxes import stored_maturity
    seen, evaluated = set(), []
    for record in records:
        context = decode_context(record.get("market_context"))
        key = (record.get("sport"), record.get("game_id"), record.get("model_version"),
               record.get("market_version"), record.get("track_version"))
        if context.get("component") != "total" or key in seen:
            continue
        seen.add(key)
        home, away = score(record.get("home_score")), score(record.get("away_score"))
        projected = number(context.get("projected_total"))
        if (record.get("snapshot_status") != "Locked" or record.get("status") != "Final"
                or home is None or away is None or projected is None):
            continue
        error = projected - home - away
        evaluated.append({"Game": record.get("game"), "Slate": record.get("slate_date"),
                          "Challenger Maturity": stored_maturity(context.get("calculation")),
                          "Game Scope": record.get("game_scope") or context.get("game_scope") or "Unknown",
                          "Totals Version": record.get("track_version"), "Projected Total": projected,
                          "Actual Total": home + away, "Absolute Error": round(abs(error), 2),
                          "Projection Bias": round(error, 2)})
    return evaluated
