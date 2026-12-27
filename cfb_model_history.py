import json
from decision_factors import encode, unpack
import math
import numbers
import os
import sqlite3
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
from challenger_totals import record_total_predictions

from history_backend_config import resolve_history_backend
from cfb_market import valid_context


DB_PATH = Path(
    os.environ.get(
        "FIRST_FIVE_EDGE_CFB_HISTORY_DB",
        Path(tempfile.gettempdir()) / "first_five_edge_cfb_model_history.sqlite3",
    )
)
MARKETS = {
    "Full Game": {
        "pick": "Side Pick",
        "segment": "Side Tracking Segment",
        "result": "Side Result",
        "confidence": "Side Confidence",
        "score": "Side Score",
    },
    "Scoring Environment": {
        "pick": "Scoring Pick",
        "segment": "Scoring Tracking Segment",
        "result": "Scoring Result",
        "confidence": "Scoring Confidence",
        "score": "Scoring Score",
    },
    "First Half": {
        "pick": "First Half Pick",
        "segment": "First Half Tracking Segment",
        "result": "First Half Result",
        "confidence": "First Half Confidence",
        "score": "First Half Score",
    },
}


class ManagedConnection:
    def __init__(self, connection):
        self.connection = connection

    def __getattr__(self, name):
        return getattr(self.connection, name)

    def __enter__(self):
        return self.connection

    def __exit__(self, exc_type, exc_value, traceback):
        if exc_type is None and hasattr(self.connection, "commit"):
            self.connection.commit()
        if hasattr(self.connection, "close"):
            self.connection.close()
        return False


def history_backend():
    return resolve_history_backend()


def using_remote_history():
    return history_backend() == "turso"


def connect(db_path=DB_PATH):
    if using_remote_history():
        import libsql

        return ManagedConnection(
            libsql.connect(
                database=os.environ["TURSO_DATABASE_URL"],
                auth_token=os.environ["TURSO_AUTH_TOKEN"],
            )
        )
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    return connection


def row_to_dict(row, columns=None):
    if isinstance(row, dict):
        return row
    if hasattr(row, "keys"):
        return {key: row[key] for key in row.keys()}
    return dict(zip(columns or [], row))


def fetch_rows(connection, query, params=()):
    cursor = connection.execute(query, params)
    columns = [column[0] for column in cursor.description or []]
    return [row_to_dict(row, columns) for row in cursor.fetchall()]


def fetch_one(connection, query, params=()):
    cursor = connection.execute(query, params)
    row = cursor.fetchone()
    if row is None:
        return None
    columns = [column[0] for column in cursor.description or []]
    return row_to_dict(row, columns)


def init_db(connection):
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS cfb_model_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            game_id TEXT NOT NULL,
            season INTEGER,
            week INTEGER,
            slate_date TEXT NOT NULL,
            market TEXT NOT NULL,
            game TEXT NOT NULL,
            away_team TEXT,
            home_team TEXT,
            scheduled_kickoff TEXT,
            market_version TEXT NOT NULL,
            model_version TEXT NOT NULL,
            pick TEXT,
            decision_tier TEXT,
            confidence TEXT,
            score REAL,
            model_margin REAL,
            projected_total REAL,
            league_total_baseline REAL,
            status TEXT,
            away_score INTEGER,
            home_score INTEGER,
            away_first_half INTEGER,
            home_first_half INTEGER,
            result TEXT,
            stored_outcome TEXT,
            data_quality TEXT,
            downgrade_reasons TEXT,
            key_factors TEXT,
            source TEXT,
            source_timestamp TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            graded_at TEXT,
            locked_at TEXT,
            snapshot_status TEXT,
            UNIQUE(game_id, market, market_version, model_version)
        )
        """
    )
    columns = {
        row.get("name")
        for row in fetch_rows(connection, "PRAGMA table_info(cfb_model_history)")
    }
    if "key_factors" not in columns:
        connection.execute(
            "ALTER TABLE cfb_model_history ADD COLUMN key_factors TEXT"
        )
    for name, sql_type in {
        "away_conference": "TEXT",
        "home_conference": "TEXT",
        "away_rank": "INTEGER",
        "home_rank": "INTEGER",
        "pregame_analysis": "TEXT",
        "decision_factors": "TEXT",
        "market_context": "TEXT",
        "game_scope": "TEXT",
    }.items():
        if name not in columns:
            connection.execute(
                f"ALTER TABLE cfb_model_history ADD COLUMN {name} {sql_type}"
            )
    connection.execute("""
        CREATE TABLE IF NOT EXISTS cfb_market_observations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            game_id TEXT NOT NULL, slate_date TEXT NOT NULL,
            model_version TEXT NOT NULL, market_version TEXT NOT NULL,
            captured_at TEXT NOT NULL, model_margin REAL, projected_total REAL,
            market_context TEXT NOT NULL,
            UNIQUE(game_id, model_version, market_version, captured_at)
        )
    """)
    connection.execute("""CREATE INDEX IF NOT EXISTS cfb_slate_release
        ON cfb_model_history(slate_date, model_version, market_version)""")
    connection.commit()


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def safe_int(value):
    try:
        if value is None or pd.isna(value):
            return None
        return int(value)
    except Exception:
        return None


def safe_float(value):
    try:
        if value is None or pd.isna(value):
            return None
        number = float(value)
        return number if math.isfinite(number) else None
    except Exception:
        return None


def db_value(value):
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, numbers.Real):
        number = float(value)
        if not math.isfinite(number):
            return None
        return int(value) if isinstance(value, numbers.Integral) else number
    return value


def db_values(values):
    return [db_value(value) for value in values]


def parse_kickoff(value):
    try:
        return pd.to_datetime(value, utc=True).to_pydatetime()
    except Exception:
        return None


def is_pregame_status(status):
    return str(status or "").strip().lower() in {
        "",
        "scheduled",
        "pre-game",
        "preview",
    }


def snapshot_is_open(row, now):
    kickoff = parse_kickoff(row.get("Scheduled Kickoff"))
    if not is_pregame_status(row.get("Status")):
        return False
    return kickoff is None or now < kickoff


def outcome_for_result(result):
    return {
        "Correct": "Hit",
        "Missed": "Miss",
        "Push": "Push",
        "No Signal": "No Edge",
    }.get(str(result or ""), "Pending")


def prediction_values(
    row,
    market,
    config,
    slate_date,
    market_version,
    model_version,
    now_text,
):
    downgrade_reasons = row.get("Downgrade Reasons") or []
    if not isinstance(downgrade_reasons, list):
        downgrade_reasons = [str(downgrade_reasons)]
    key_factors = row.get("Key Factors List") or []
    if not isinstance(key_factors, list):
        key_factors = [str(key_factors)]
    return {
        "game_id": str(row.get("Game ID") or ""),
        "season": safe_int(row.get("Season")),
        "week": safe_int(row.get("Week")),
        "slate_date": str(slate_date),
        "market": market,
        "game": row.get("Game"),
        "game_scope": row.get("Game Scope"),
        "away_team": row.get("Away"),
        "home_team": row.get("Home"),
        "away_conference": row.get("Away Conference"),
        "home_conference": row.get("Home Conference"),
        "away_rank": safe_int(row.get("Away Rank")),
        "home_rank": safe_int(row.get("Home Rank")),
        "pregame_analysis": row.get("Pregame Analysis"),
        "decision_factors": encode(unpack(row.get("Decision Factors")).get(
            {"Full Game": "Game", "Scoring Environment": "Total"}.get(market))),
        "market_context": (
            json.dumps(context, allow_nan=False)
            if (context := valid_context(row.get("Market Context"), row.get("Scheduled Kickoff"), now_text))
            else None
        ),
        "scheduled_kickoff": row.get("Scheduled Kickoff"),
        "market_version": market_version,
        "model_version": model_version,
        "pick": row.get(config["pick"]),
        "decision_tier": row.get(config["segment"]),
        "confidence": row.get(config["confidence"]),
        "score": safe_float(row.get(config["score"])),
        "model_margin": safe_float(row.get("Model Margin")),
        "projected_total": safe_float(row.get("Projected Total")),
        "league_total_baseline": safe_float(
            row.get("League Total Baseline")
        ),
        "status": row.get("Status"),
        "data_quality": row.get("Data Quality"),
        "downgrade_reasons": "; ".join(downgrade_reasons),
        "key_factors": json.dumps(key_factors),
        "source": row.get("Source"),
        "source_timestamp": row.get("Source Timestamp"),
        "created_at": now_text,
        "updated_at": now_text,
        "locked_at": None,
        "snapshot_status": "Pregame",
    }


def result_values(row, config, now_text):
    result = row.get(config["result"]) or "Pending"
    return {
        "status": row.get("Status"),
        "away_score": safe_int(row.get("Away Score")),
        "home_score": safe_int(row.get("Home Score")),
        "away_first_half": safe_int(row.get("Away First Half")),
        "home_first_half": safe_int(row.get("Home First Half")),
        "result": result,
        "stored_outcome": outcome_for_result(result),
        "updated_at": now_text,
        "graded_at": now_text
        if result in {"Correct", "Missed", "Push"}
        else None,
    }


def existing_snapshot(
    connection, game_id, market, market_version, model_version
):
    return fetch_one(
        connection,
        """
        SELECT *
        FROM cfb_model_history
        WHERE game_id = ?
          AND market = ?
          AND market_version = ?
          AND model_version = ?
        """,
        (str(game_id), market, market_version, model_version),
    )


def insert_prediction(connection, values):
    columns = list(values)
    placeholders = ", ".join(["?"] * len(columns))
    connection.execute(
        f"""
        INSERT INTO cfb_model_history ({", ".join(columns)})
        VALUES ({placeholders})
        """,
        db_values(values[column] for column in columns),
    )


def update_open_prediction(connection, row_id, values):
    mutable = [
        "pick",
        "decision_tier",
        "confidence",
        "score",
        "model_margin",
        "projected_total",
        "league_total_baseline",
        "decision_factors",
        "status",
        "data_quality",
        "downgrade_reasons",
        "key_factors",
        "source",
        "source_timestamp",
        "scheduled_kickoff",
        "updated_at",
    ]
    for column in ("pregame_analysis", "market_context", "away_conference", "home_conference", "away_rank", "home_rank", "game_scope"):
        if db_value(values.get(column)) is not None:
            mutable.append(column)
    connection.execute(
        f"""
        UPDATE cfb_model_history
        SET {", ".join(f"{column} = ?" for column in mutable)}
        WHERE id = ? AND snapshot_status = 'Pregame'
        """,
        db_values([values[column] for column in mutable] + [row_id]),
    )


def update_result(connection, row_id, values, should_lock):
    connection.execute(
        """
        UPDATE cfb_model_history
        SET status = ?,
            away_score = ?,
            home_score = ?,
            away_first_half = ?,
            home_first_half = ?,
            result = ?,
            stored_outcome = ?,
            updated_at = ?,
            graded_at = COALESCE(graded_at, ?),
            locked_at = CASE
                WHEN ? THEN COALESCE(locked_at, ?)
                ELSE locked_at
            END,
            snapshot_status = CASE
                WHEN ? THEN 'Locked'
                ELSE snapshot_status
            END
        WHERE id = ?
        """,
        db_values((
            values["status"],
            values["away_score"],
            values["home_score"],
            values["away_first_half"],
            values["home_first_half"],
            values["result"],
            values["stored_outcome"],
            values["updated_at"],
            values["graded_at"],
            should_lock,
            values["updated_at"],
            should_lock,
            row_id,
        )),
    )


def repair_cfb_scopes(connection, games):
    """Correct only classification metadata for matching ESPN events, never picks."""
    from cfb_data import cfb_game_scope, CFP_ROUNDS

    candidates = {}
    for _, game in games.iterrows():
        scope = cfb_game_scope(game)
        if scope not in (*CFP_ROUNDS, "CFP", "Bowl", "Conference Championship"):
            continue
        key = (str(game["game_id"]), int(game["season"]),
               game["game_date_dt"].tz_convert("America/New_York").date().isoformat(),
               game["away_team"], game["home_team"])
        candidates.setdefault(key, set()).add(scope)
    if not candidates:
        return 0
    ids = sorted({key[0] for key in candidates})
    placeholders = ",".join("?" for _ in ids)
    rows = fetch_rows(connection, f"""SELECT id, game_id, season, slate_date, away_team, home_team, game_scope
        FROM cfb_model_history WHERE game_id IN ({placeholders}) AND
        (game_scope IS NULL OR game_scope IN ('', 'Unknown', 'CFP', 'Regular Season', 'Bowl'))""",
        tuple(ids))
    changed = 0
    for row in rows:
        key = tuple(row[k] for k in ("game_id", "season", "slate_date", "away_team", "home_team"))
        labels = candidates.get(key, set())
        if len(labels) != 1:
            continue
        label = next(iter(labels))
        old = row["game_scope"]
        if label == old or (old == "CFP" and label not in CFP_ROUNDS):
            continue
        connection.execute("UPDATE cfb_model_history SET game_scope=? WHERE id=? AND game_scope IS ?",
                           (label, row["id"], old))
        changed += 1
    return changed


def record_cfb_history(
    slate,
    slate_date,
    market_version,
    model_version,
    db_path=DB_PATH,
    season_games=None,
):
    counts = {
        "inserted": 0,
        "refreshed": 0,
        "locked_or_graded": 0,
        "skipped_without_snapshot": 0,
    }
    if slate is None or slate.empty:
        return counts

    now = datetime.now(timezone.utc)
    now_text = now.isoformat(timespec="microseconds")
    with connect(db_path) as connection:
        init_db(connection)
        if season_games is not None:
            counts["scope_corrections"] = repair_cfb_scopes(connection, season_games)
        for _, row in slate.iterrows():
            game_id = row.get("Game ID")
            if not game_id:
                continue
            open_snapshot = snapshot_is_open(row, now)
            context = valid_context(row.get("Market Context"), row.get("Scheduled Kickoff"), now)
            saved_full = existing_snapshot(connection, game_id, "Full Game", market_version, model_version)
            if open_snapshot and context and (not saved_full or saved_full.get("snapshot_status") == "Pregame"):
                connection.execute("""
                    INSERT OR IGNORE INTO cfb_market_observations
                    (game_id, slate_date, model_version, market_version, captured_at,
                     model_margin, projected_total, market_context)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, db_values((str(game_id), str(slate_date), model_version, market_version,
                                context["captured_at"], safe_float(row.get("Model Margin")),
                                safe_float(row.get("Projected Total")), json.dumps(context, allow_nan=False))))
            for market, config in MARKETS.items():
                existing = existing_snapshot(
                    connection,
                    game_id,
                    market,
                    market_version,
                    model_version,
                )
                prediction = prediction_values(
                    row,
                    market,
                    config,
                    slate_date,
                    market_version,
                    model_version,
                    now_text,
                )
                result = result_values(row, config, now_text)

                if existing is None:
                    if not open_snapshot:
                        counts["skipped_without_snapshot"] += 1
                        continue
                    prediction.update(result)
                    insert_prediction(connection, prediction)
                    counts["inserted"] += 1
                    continue

                if (
                    existing.get("snapshot_status") == "Pregame"
                    and open_snapshot
                ):
                    update_open_prediction(connection, existing["id"], prediction)
                    update_result(connection, existing["id"], result, False)
                    counts["refreshed"] += 1
                    continue

                update_result(connection, existing["id"], result, True)
                counts["locked_or_graded"] += 1
        record_total_predictions(connection, "CFB", slate, slate_date, market_version, model_version, now_text)
        connection.commit()
        stored_quotes = fetch_one(connection, """
            SELECT COUNT(*) AS count FROM cfb_model_history
            WHERE slate_date=? AND model_version=? AND market_version=?
              AND market='Full Game' AND market_context IS NOT NULL
        """, (str(slate_date), model_version, market_version))
        print(f"CFB stored game-card market coverage: {stored_quotes['count']}/{len(slate)} slate games.")
    return counts


def pending_cfb_snapshots(connection, start_date, end_date):
    return fetch_rows(
        connection,
        """
        SELECT *
        FROM cfb_model_history
        WHERE slate_date BETWEEN ? AND ?
          AND (
              LOWER(COALESCE(status, '')) NOT IN (
                  'final', 'game over', 'completed early', 'full time',
                  'full-time'
              )
              OR result IS NULL
              OR result = 'Pending'
          )
        ORDER BY slate_date, market_version, model_version, game_id, market
        """,
        (str(start_date), str(end_date)),
    )


def load_pending_cfb_snapshots(
    through_date=None,
    lookback_days=14,
    db_path=DB_PATH,
):
    through_date = through_date or date.today()
    start_date = through_date - timedelta(days=max(0, lookback_days))
    connection = connect(db_path)
    try:
        init_db(connection)
        return pending_cfb_snapshots(connection, start_date, through_date)
    finally:
        connection.close()


def completed_result(row):
    completed = row.get("completed")
    if completed is not None and not pd.isna(completed) and bool(completed):
        return True
    return str(row.get("status") or "").strip().lower() in {
        "final",
        "game over",
        "completed early",
        "full time",
        "full-time",
    }


def stored_result_values(snapshot, row, now_text):
    status = "Final" if completed_result(row) else row.get("status")
    away_score = safe_int(row.get("away_score"))
    home_score = safe_int(row.get("home_score"))
    away_half = safe_int(row.get("away_first_half"))
    home_half = safe_int(row.get("home_first_half"))
    final = completed_result(row)
    pick = snapshot.get("pick")
    result = snapshot.get("result") or "Pending"

    if final:
        if snapshot.get("market") == "Scoring Environment":
            baseline = safe_float(snapshot.get("league_total_baseline"))
            if pick == "Neutral Scoring Environment" or pick == "Pass":
                result = "No Signal"
            elif None in {away_score, home_score, baseline}:
                result = "Pending"
            else:
                actual_total = away_score + home_score
                if pick == "High Scoring Environment":
                    result = "Correct" if actual_total > baseline else "Missed"
                else:
                    result = "Correct" if actual_total < baseline else "Missed"
        elif snapshot.get("market") == "First Half":
            if not pick or pick == "Pass":
                result = "No Signal"
            elif None in {away_half, home_half}:
                result = "Pending"
            elif away_half == home_half:
                result = "Push"
            else:
                winner = (
                    snapshot.get("away_team")
                    if away_half > home_half
                    else snapshot.get("home_team")
                )
                result = "Correct" if pick == winner else "Missed"
        else:
            if not pick or pick == "Pass":
                result = "No Signal"
            elif None in {away_score, home_score}:
                result = "Pending"
            elif away_score == home_score:
                result = "Push"
            else:
                winner = (
                    snapshot.get("away_team")
                    if away_score > home_score
                    else snapshot.get("home_team")
                )
                result = "Correct" if pick == winner else "Missed"

    return {
        "status": status,
        "away_score": away_score,
        "home_score": home_score,
        "away_first_half": away_half,
        "home_first_half": home_half,
        "result": result,
        "stored_outcome": outcome_for_result(result),
        "updated_at": now_text,
        "graded_at": now_text
        if final and result in {"Correct", "Missed", "Push", "No Signal"}
        else None,
    }


def reconcile_cfb_history(
    results,
    snapshots,
    apply=False,
    db_path=DB_PATH,
    now=None,
):
    counts = {
        "candidates": len(snapshots),
        "matched": 0,
        "final": 0,
        "still_pending": 0,
        "unmatched": 0,
        "updated": 0,
    }
    details = []
    if results is None or results.empty:
        counts["unmatched"] = len(snapshots)
        return counts, details

    current_rows = {
        str(row.get("game_id") or ""): row
        for _, row in results.iterrows()
        if row.get("game_id")
    }
    reconciliation_time = now or utc_now()
    updates = []
    for snapshot in snapshots:
        game_id = str(snapshot.get("game_id") or "")
        current = current_rows.get(game_id)
        if current is None:
            counts["unmatched"] += 1
            details.append(
                {
                    "game_id": game_id,
                    "game": snapshot.get("game"),
                    "status": "Unmatched",
                }
            )
            continue

        counts["matched"] += 1
        final = completed_result(current)
        counts["final" if final else "still_pending"] += 1
        values = stored_result_values(snapshot, current, reconciliation_time)
        updates.append((snapshot, values, not is_pregame_status(values["status"])))
        details.append(
            {
                "game_id": game_id,
                "game": snapshot.get("game"),
                "market": snapshot.get("market"),
                "market_version": snapshot.get("market_version"),
                "model_version": snapshot.get("model_version"),
                "result": values["result"],
                "status": "Would update" if not apply else "Updated",
            }
        )

    if apply and updates:
        connection = connect(db_path)
        try:
            init_db(connection)
            for snapshot, values, should_lock in updates:
                update_result(connection, snapshot["id"], values, should_lock)
                counts["updated"] += 1
            connection.commit()
        finally:
            connection.close()

    return counts, details


def load_cfb_history(
    model_version=None,
    market_version=None,
    db_path=DB_PATH,
    slate_date=None,
):
    with connect(db_path) as connection:
        if slate_date is None:
            init_db(connection)
        where = []
        params = []
        if slate_date is not None:
            where.append("slate_date = ?")
            params.append(str(slate_date))
        if model_version:
            where.append("model_version = ?")
            params.append(model_version)
        if market_version:
            where.append("market_version = ?")
            params.append(market_version)
        where_clause = f"WHERE {' AND '.join(where)}" if where else ""
        return fetch_rows(
            connection,
            f"""
            SELECT *
            FROM cfb_model_history
            {where_clause}
            ORDER BY slate_date DESC, scheduled_kickoff DESC, game, market
            """,
            params,
        )


def load_cfb_performance_summary(
    model_version=None,
    market_version=None,
    db_path=DB_PATH,
):
    rows = load_cfb_history(model_version, market_version, db_path)
    graded = [
        row for row in rows if row.get("result") in {"Correct", "Missed", "Push"}
    ]
    return {
        "snapshots": len(rows),
        "completed": len(graded),
        "official": sum(
            1 for row in rows if row.get("decision_tier") == "Official"
        ),
        "leans": sum(1 for row in rows if row.get("decision_tier") == "Lean"),
        "watches": sum(
            1 for row in rows if row.get("decision_tier") == "Watch"
        ),
        "storage_backend": "Turso" if using_remote_history() else "SQLite",
        "db_path": (
            os.environ.get("TURSO_DATABASE_URL", "")
            if using_remote_history()
            else str(db_path)
        ),
    }


def performance_group(label, rows):
    hits = sum(1 for row in rows if row.get("result") == "Correct")
    misses = sum(1 for row in rows if row.get("result") == "Missed")
    pushes = sum(1 for row in rows if row.get("result") == "Push")
    pending = sum(1 for row in rows if row.get("result") == "Pending")
    return {
        "Segment": label,
        "Decisions": len(rows),
        "Hits": hits,
        "Misses": misses,
        "Pushes": pushes,
        "Pending": pending,
        "Win Rate": round(hits / (hits + misses), 4)
        if hits + misses
        else None,
    }


def load_cfb_performance_tables(
    model_version=None,
    market_version=None,
    db_path=DB_PATH,
):
    rows = load_cfb_history(model_version, market_version, db_path)
    tracked = [
        row
        for row in rows
        if row.get("decision_tier") in {"Official", "Lean", "Watch"}
    ]
    return {
        "tier": [
            performance_group(
                tier,
                [row for row in tracked if row.get("decision_tier") == tier],
            )
            for tier in ["Official", "Lean", "Watch"]
        ],
        "market": [
            performance_group(
                market,
                [row for row in tracked if row.get("market") == market],
            )
            for market in MARKETS
        ],
        "history": tracked,
    }
