import math
import numbers
import os
import sqlite3
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
from challenger_totals import record_total_predictions
from basketball_cards import encode_card_context
from market_forward import init_market_db, persist_market_row

from history_backend_config import resolve_history_backend


DB_PATH = Path(
    os.environ.get(
        "FIRST_FIVE_EDGE_WNBA_HISTORY_DB",
        Path(tempfile.gettempdir()) / "first_five_edge_wnba_model_history.sqlite3",
    )
)


def history_backend():
    return resolve_history_backend()


def using_remote_history():
    return history_backend() == "turso"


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
    return ManagedConnection(connection)


def row_to_dict(row, columns=None):
    if isinstance(row, dict):
        return row
    if hasattr(row, "keys"):
        return {key: row[key] for key in row.keys()}
    if columns:
        return dict(zip(columns, row))

    return dict(row)


def fetch_rows(connection, query, params=()):
    cursor = connection.execute(query, params)
    rows = cursor.fetchall()
    columns = [column[0] for column in cursor.description or []]
    return [row_to_dict(row, columns) for row in rows]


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
        CREATE TABLE IF NOT EXISTS wnba_model_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            game_id TEXT NOT NULL,
            season INTEGER,
            slate_date TEXT NOT NULL,
            game_time TEXT,
            game TEXT NOT NULL,
            away_team TEXT,
            home_team TEXT,
            market_version TEXT NOT NULL,
            model_version TEXT NOT NULL,
            model_signal TEXT,
            side_edge TEXT,
            predicted_winner TEXT,
            confidence TEXT,
            edge_score REAL,
            scoring_edge TEXT,
            model_margin REAL,
            projected_total REAL,
            league_total_baseline REAL,
            away_prior_games INTEGER,
            home_prior_games INTEGER,
            rest_edge REAL,
            status TEXT,
            away_score INTEGER,
            home_score INTEGER,
            actual_winner TEXT,
            actual_total REAL,
            side_result TEXT,
            scoring_result TEXT,
            side_tracking_segment TEXT,
            side_discovery_pick TEXT,
            side_discovery_label TEXT,
            side_discovery_result TEXT,
            scoring_tracking_segment TEXT,
            scoring_discovery_pick TEXT,
            scoring_discovery_label TEXT,
            scoring_discovery_result TEXT,
            margin_error REAL,
            total_error REAL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            graded_at TEXT,
            locked_at TEXT,
            snapshot_status TEXT,
            UNIQUE(game_id, market_version, model_version)
        )
        """
    )
    columns = {
        row["name"]
        for row in fetch_rows(connection, "PRAGMA table_info(wnba_model_history)")
    }
    if "locked_at" not in columns:
        connection.execute("ALTER TABLE wnba_model_history ADD COLUMN locked_at TEXT")
    if "snapshot_status" not in columns:
        connection.execute(
            "ALTER TABLE wnba_model_history ADD COLUMN snapshot_status TEXT"
        )
    discovery_columns = {
        "card_context": "TEXT",
        "side_tracking_segment": "TEXT",
        "side_discovery_pick": "TEXT",
        "side_discovery_label": "TEXT",
        "side_discovery_result": "TEXT",
        "scoring_tracking_segment": "TEXT",
        "scoring_discovery_pick": "TEXT",
        "scoring_discovery_label": "TEXT",
        "scoring_discovery_result": "TEXT",
    }
    for column, column_type in discovery_columns.items():
        if column not in columns:
            connection.execute(
                f"ALTER TABLE wnba_model_history ADD COLUMN {column} {column_type}"
            )
    connection.execute("""CREATE INDEX IF NOT EXISTS wnba_slate_release
        ON wnba_model_history(slate_date, model_version, market_version)""")
    connection.commit()


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def safe_int(value):
    if value is None or value == "":
        return None
    try:
        if pd.isna(value):
            return None
        return int(value)
    except Exception:
        return None


def safe_float(value):
    try:
        if pd.isna(value):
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
        if isinstance(value, numbers.Integral):
            return int(value)
        return number
    return value


def db_values(values):
    return [db_value(value) for value in values]


def is_final(row):
    return is_final_status(row.get("Status"))


def is_final_status(status):
    return str(status or "").strip().lower() in [
        "final",
        "game over",
        "full time",
        "full-time",
    ]


def is_snapshot_eligible(row):
    status = str(row.get("Status", "")).strip().lower()
    return status in ["scheduled", "pre-game", "preview"]


def is_pregame_status(status):
    return str(status or "").strip().lower() in [
        "",
        "scheduled",
        "pre-game",
        "preview",
        "postponed",
    ]


def is_settleable_result(row):
    return (
        is_final(row)
        and safe_int(row.get("Away Score")) is not None
        and safe_int(row.get("Home Score")) is not None
        and bool(row.get("Actual Winner"))
        and safe_float(row.get("Actual Total")) is not None
    )


def prediction_values(row, slate_date, market_version, model_version, now):
    return {
        "card_context": encode_card_context(row),
        "game_id": str(row.get("Game ID") or row.get("game_id") or ""),
        "season": safe_int(row.get("Season")),
        "slate_date": str(slate_date),
        "game_time": row.get("Game Time"),
        "game": row.get("Game"),
        "away_team": row.get("Away"),
        "home_team": row.get("Home"),
        "market_version": market_version,
        "model_version": model_version,
        "model_signal": row.get("Model Signal"),
        "side_edge": row.get("Side Edge"),
        "predicted_winner": row.get("Predicted Winner"),
        "confidence": row.get("Confidence"),
        "edge_score": safe_float(row.get("Edge Score")),
        "scoring_edge": row.get("Scoring Edge"),
        "model_margin": safe_float(row.get("Model Margin")),
        "projected_total": safe_float(row.get("Projected Total")),
        "league_total_baseline": safe_float(row.get("League Total Baseline")),
        "away_prior_games": safe_int(row.get("Away Prior Games")),
        "home_prior_games": safe_int(row.get("Home Prior Games")),
        "rest_edge": safe_float(row.get("Rest Edge")),
        "side_tracking_segment": row.get("Side Tracking Segment"),
        "side_discovery_pick": row.get("Side Discovery Pick"),
        "side_discovery_label": row.get("Side Discovery Label"),
        "side_discovery_result": row.get("Side Discovery Result"),
        "scoring_tracking_segment": row.get("Scoring Tracking Segment"),
        "scoring_discovery_pick": row.get("Scoring Discovery Pick"),
        "scoring_discovery_label": row.get("Scoring Discovery Label"),
        "scoring_discovery_result": row.get("Scoring Discovery Result"),
        "status": row.get("Status"),
        "created_at": now,
        "updated_at": now,
        "locked_at": None,
        "snapshot_status": "Pregame",
    }


def grade_side(edge, pick, actual_winner, completed):
    if edge in [None, "", "Pass"] or not pick:
        return "No Signal"
    if not completed or actual_winner is None:
        return "Pending"
    return "Correct" if pick == actual_winner else "Missed"


def grade_scoring(edge, actual_total, baseline, completed):
    if edge in [None, "", "Neutral Scoring Environment"]:
        return "No Signal"
    if not completed or actual_total is None or baseline is None:
        return "Pending"
    if edge == "High Scoring Environment":
        return "Correct" if actual_total > baseline else "Missed"
    if edge == "Low Scoring Environment":
        return "Correct" if actual_total < baseline else "Missed"
    return "No Signal"


def result_values(row, now, stored=None):
    stored = stored or {}
    away_score = safe_int(row.get("Away Score"))
    home_score = safe_int(row.get("Home Score"))
    actual_total = safe_float(row.get("Actual Total"))
    model_margin = safe_float(
        stored["model_margin"]
        if "model_margin" in stored
        else row.get("Model Margin")
    )
    projected_total = safe_float(
        stored["projected_total"]
        if "projected_total" in stored
        else row.get("Projected Total")
    )

    actual_margin = None
    if away_score is not None and home_score is not None:
        actual_margin = home_score - away_score

    margin_error = None
    if model_margin is not None and actual_margin is not None:
        margin_error = abs(model_margin - actual_margin)

    total_error = None
    if projected_total is not None and actual_total is not None:
        total_error = abs(projected_total - actual_total)

    actual_winner = row.get("Actual Winner")
    completed = is_final(row)
    side_edge = stored.get("side_edge", row.get("Side Edge"))
    predicted_winner = stored.get(
        "predicted_winner",
        row.get("Predicted Winner"),
    )
    scoring_edge = stored.get("scoring_edge", row.get("Scoring Edge"))
    league_baseline = safe_float(
        stored.get(
            "league_total_baseline",
            row.get("League Total Baseline"),
        )
    )
    side_segment = stored.get(
        "side_tracking_segment",
        row.get("Side Tracking Segment"),
    )
    scoring_segment = stored.get(
        "scoring_tracking_segment",
        row.get("Scoring Tracking Segment"),
    )
    side_discovery_pick = stored.get(
        "side_discovery_pick",
        row.get("Side Discovery Pick"),
    )
    scoring_discovery_pick = stored.get(
        "scoring_discovery_pick",
        row.get("Scoring Discovery Pick"),
    )

    return {
        "status": row.get("Status"),
        "away_score": away_score,
        "home_score": home_score,
        "actual_winner": actual_winner,
        "actual_total": actual_total,
        "side_result": grade_side(
            side_edge,
            predicted_winner,
            actual_winner,
            completed,
        ),
        "scoring_result": grade_scoring(
            scoring_edge,
            actual_total,
            league_baseline,
            completed,
        ),
        "side_discovery_result": grade_side(
            "Discovery" if side_segment in ["Lean", "Watch"] else "Pass",
            side_discovery_pick,
            actual_winner,
            completed,
        ),
        "scoring_discovery_result": grade_scoring(
            (
                scoring_discovery_pick
                if scoring_segment in ["Lean", "Watch"]
                else "Neutral Scoring Environment"
            ),
            actual_total,
            league_baseline,
            completed,
        ),
        "margin_error": margin_error,
        "total_error": total_error,
        "updated_at": now,
        "graded_at": now if is_final(row) else None,
    }


def existing_snapshot(connection, game_id, market_version, model_version):
    return fetch_one(
        connection,
        """
        SELECT id, locked_at, snapshot_status,
               side_edge, predicted_winner, scoring_edge,
               model_margin, projected_total, league_total_baseline,
               side_tracking_segment, side_discovery_pick,
               scoring_tracking_segment, scoring_discovery_pick
        FROM wnba_model_history
        WHERE game_id = ?
          AND market_version = ?
          AND model_version = ?
        """,
        (str(game_id), market_version, model_version),
    )


def stored_snapshot_is_locked(row):
    if row is None:
        return False
    return row.get("snapshot_status") == "Locked" or bool(row.get("locked_at"))


def insert_prediction(connection, row_values):
    columns = list(row_values.keys())
    placeholders = ", ".join(["?"] * len(columns))
    connection.execute(
        f"""
        INSERT INTO wnba_model_history ({", ".join(columns)})
        VALUES ({placeholders})
        """,
        db_values(row_values[column] for column in columns),
    )


def update_prediction(connection, row_values):
    identity_columns = {"game_id", "market_version", "model_version", "created_at"}
    update_columns = [
        column for column in row_values if column not in identity_columns
    ]
    assignments = ", ".join(f"{column} = ?" for column in update_columns)
    connection.execute(
        f"""
        UPDATE wnba_model_history
        SET {assignments}
        WHERE game_id = ?
          AND market_version = ?
          AND model_version = ?
        """,
        db_values(
            [
                *[row_values[column] for column in update_columns],
                row_values["game_id"],
                row_values["market_version"],
                row_values["model_version"],
            ]
        ),
    )


def update_result(connection, game_id, market_version, model_version, values):
    should_lock = not is_pregame_status(values["status"])
    connection.execute(
        """
        UPDATE wnba_model_history
        SET status = ?,
            away_score = ?,
            home_score = ?,
            actual_winner = ?,
            actual_total = ?,
            side_result = ?,
            scoring_result = ?,
            side_discovery_result = ?,
            scoring_discovery_result = ?,
            margin_error = ?,
            total_error = ?,
            updated_at = ?,
            graded_at = COALESCE(graded_at, ?),
            locked_at = CASE
                WHEN ? THEN COALESCE(locked_at, ?)
                ELSE locked_at
            END,
            snapshot_status = CASE
                WHEN ? THEN 'Locked'
                ELSE COALESCE(snapshot_status, 'Pregame')
            END
        WHERE game_id = ?
          AND market_version = ?
          AND model_version = ?
        """,
        db_values(
            (
                values["status"],
                values["away_score"],
                values["home_score"],
                values["actual_winner"],
                values["actual_total"],
                values["side_result"],
                values["scoring_result"],
                values["side_discovery_result"],
                values["scoring_discovery_result"],
                values["margin_error"],
                values["total_error"],
                values["updated_at"],
                values["graded_at"],
                should_lock,
                values["updated_at"],
                should_lock,
                str(game_id),
                market_version,
                model_version,
            )
        ),
    )


def record_wnba_history(
    slate,
    slate_date,
    market_version,
    model_version,
    db_path=DB_PATH,
):
    if slate is None or slate.empty:
        return {
            "inserted": 0,
            "updated": 0,
            "skipped_without_snapshot": 0,
        }

    counts = {
        "inserted": 0,
        "updated": 0,
        "skipped_without_snapshot": 0,
    }
    now = utc_now()
    with connect(db_path) as connection:
        init_db(connection)
        init_market_db(connection)
        for _, row in slate.iterrows():
            game_id = row.get("Game ID") or row.get("game_id")
            if not game_id:
                continue

            existing = existing_snapshot(
                connection,
                game_id,
                market_version,
                model_version,
            )

            prediction = existing
            if is_snapshot_eligible(row) and (not existing or not stored_snapshot_is_locked(existing)):
                prediction = prediction_values(row, slate_date, market_version, model_version, now)
            persist_market_row(connection, "WNBA", row, prediction, model_version, market_version, now)
            if existing is None and prediction:
                insert_prediction(connection, prediction)
                counts["inserted"] += 1
                continue

            if existing is None:
                counts["skipped_without_snapshot"] += 1
                continue

            if is_snapshot_eligible(row) and not stored_snapshot_is_locked(existing):
                update_prediction(connection, prediction)
                counts["updated"] += 1
                continue

            update_result(
                connection,
                game_id,
                market_version,
                model_version,
                result_values(row, now, existing),
            )
            counts["updated"] += 1

        record_total_predictions(connection, "WNBA", slate, slate_date, market_version, model_version, now)
        connection.commit()

    return counts


def pending_wnba_snapshots(connection, start_date, end_date):
    return fetch_rows(
        connection,
        """
        SELECT *
        FROM wnba_model_history
        WHERE slate_date BETWEEN ? AND ?
          AND (
              LOWER(COALESCE(status, '')) NOT IN (
                  'final', 'game over', 'full time', 'full-time'
              )
              OR side_result = 'Pending'
              OR scoring_result = 'Pending'
              OR side_discovery_result = 'Pending'
              OR scoring_discovery_result = 'Pending'
          )
        ORDER BY slate_date, market_version, model_version, game_id
        """,
        (str(start_date), str(end_date)),
    )


def load_pending_wnba_snapshots(
    through_date=None,
    lookback_days=30,
    db_path=DB_PATH,
):
    through_date = through_date or date.today()
    start_date = through_date - timedelta(days=max(0, lookback_days))
    with connect(db_path) as connection:
        init_db(connection)
        return pending_wnba_snapshots(connection, start_date, through_date)


def reconcile_wnba_history(
    slate,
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
    if slate is None or slate.empty:
        counts["unmatched"] = len(snapshots)
        return counts, details

    current_rows = {}
    for _, row in slate.iterrows():
        game_id = row.get("Game ID") or row.get("game_id")
        if game_id:
            current_rows[str(game_id)] = row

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
        if not is_settleable_result(current):
            counts["still_pending"] += 1
            details.append(
                {
                    "game_id": game_id,
                    "game": snapshot.get("game"),
                    "status": "Still pending",
                }
            )
            continue

        counts["final"] += 1
        values = result_values(current, reconciliation_time, snapshot)
        updates.append((snapshot, values))
        details.append(
            {
                "game_id": game_id,
                "game": snapshot.get("game"),
                "market_version": snapshot.get("market_version"),
                "model_version": snapshot.get("model_version"),
                "side_result": values["side_result"],
                "scoring_result": values["scoring_result"],
                "status": "Would update" if not apply else "Updated",
            }
        )

    if apply and updates:
        with connect(db_path) as connection:
            init_db(connection)
            for snapshot, values in updates:
                update_result(
                    connection,
                    snapshot["game_id"],
                    snapshot["market_version"],
                    snapshot["model_version"],
                    values,
                )
                counts["updated"] += 1
            connection.commit()

    return counts, details


def load_wnba_history(model_version=None, market_version=None, db_path=DB_PATH, slate_date=None):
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
        try:
            rows = fetch_rows(
                connection,
                f"""
                SELECT *
                FROM wnba_model_history
                {where_clause}
                ORDER BY slate_date DESC, game_time DESC, game
                """,
                params,
            )
        except Exception as exc:
            if slate_date is not None and "no such table" in str(exc).lower():
                return []
            raise

    return rows


def accuracy(rows, field):
    graded = [row for row in rows if row.get(field) in ["Correct", "Missed"]]
    if not graded:
        return 0.0
    correct = sum(1 for row in graded if row.get(field) == "Correct")
    return round(correct / len(graded), 4)


def avg(values):
    numbers = [safe_float(value) for value in values if safe_float(value) is not None]
    if not numbers:
        return 0.0
    return round(sum(numbers) / len(numbers), 2)


def performance_row(label, rows):
    side_signals = [
        row
        for row in rows
        if row.get("side_edge") not in [None, "", "Pass"]
    ]
    scoring_signals = [
        row
        for row in rows
        if row.get("scoring_edge")
        not in [None, "", "Neutral Scoring Environment"]
    ]
    completed = [row for row in rows if is_final_status(row.get("status"))]

    return {
        "Segment": label,
        "Snapshots": len(rows),
        "Completed": len(completed),
        "Side Signals": len(side_signals),
        "Side Accuracy": accuracy(side_signals, "side_result"),
        "Scoring Signals": len(scoring_signals),
        "Scoring Accuracy": accuracy(scoring_signals, "scoring_result"),
        "Margin MAE": avg(row.get("margin_error") for row in completed),
        "Total MAE": avg(row.get("total_error") for row in completed),
    }


def load_wnba_performance_summary(
    model_version=None,
    market_version=None,
    db_path=DB_PATH,
):
    rows = load_wnba_history(model_version, market_version, db_path)
    side_signals = [
        row
        for row in rows
        if row.get("side_edge") not in [None, "", "Pass"]
    ]
    scoring_signals = [
        row
        for row in rows
        if row.get("scoring_edge")
        not in [None, "", "Neutral Scoring Environment"]
    ]
    completed = [row for row in rows if is_final_status(row.get("status"))]

    margin_errors = [
        safe_float(row.get("margin_error"))
        for row in completed
        if safe_float(row.get("margin_error")) is not None
    ]
    total_errors = [
        safe_float(row.get("total_error"))
        for row in completed
        if safe_float(row.get("total_error")) is not None
    ]

    return {
        "snapshots": len(rows),
        "completed": len(completed),
        "side_signal_games": len(side_signals),
        "side_signal_accuracy": accuracy(side_signals, "side_result"),
        "scoring_signal_games": len(scoring_signals),
        "scoring_signal_accuracy": accuracy(scoring_signals, "scoring_result"),
        "margin_mae": round(sum(margin_errors) / len(margin_errors), 2)
        if margin_errors
        else 0.0,
        "total_mae": round(sum(total_errors) / len(total_errors), 2)
        if total_errors
        else 0.0,
        "storage_backend": "Turso" if using_remote_history() else "SQLite",
        "db_path": (
            os.environ.get("TURSO_DATABASE_URL", "")
            if using_remote_history()
            else str(db_path)
        ),
    }


def load_wnba_performance_tables(
    model_version=None,
    market_version=None,
    db_path=DB_PATH,
):
    rows = load_wnba_history(model_version, market_version, db_path)
    if not rows:
        return {
            "core": [],
            "confidence": [],
            "side_location": [],
            "scoring": [],
            "history": [],
            "rest": [],
            "recent": [],
        }

    confidence_rows = []
    for confidence in ["A", "B", "C", "Pass"]:
        group = [row for row in rows if row.get("confidence") == confidence]
        if group:
            confidence_rows.append(performance_row(confidence, group))

    side_signals = [
        row
        for row in rows
        if row.get("side_edge") not in [None, "", "Pass"]
    ]
    home_edges = [
        row
        for row in side_signals
        if str(row.get("side_edge", "")).startswith(f"{row.get('home_team')} ")
    ]
    road_edges = [
        row
        for row in side_signals
        if not str(row.get("side_edge", "")).startswith(f"{row.get('home_team')} ")
    ]

    high_scoring = [
        row for row in rows if row.get("scoring_edge") == "High Scoring Environment"
    ]
    low_scoring = [
        row for row in rows if row.get("scoring_edge") == "Low Scoring Environment"
    ]

    established = [
        row
        for row in rows
        if min(
            safe_int(row.get("away_prior_games")) or 0,
            safe_int(row.get("home_prior_games")) or 0,
        )
        >= 5
    ]
    limited = [
        row
        for row in rows
        if min(
            safe_int(row.get("away_prior_games")) or 0,
            safe_int(row.get("home_prior_games")) or 0,
        )
        < 5
    ]

    rest_advantage = [
        row for row in rows if abs(safe_float(row.get("rest_edge")) or 0.0) >= 1
    ]
    neutral_rest = [
        row for row in rows if abs(safe_float(row.get("rest_edge")) or 0.0) < 1
    ]

    recent_rows = rows[:50]

    return {
        "core": [performance_row("All Snapshots", rows)],
        "confidence": confidence_rows,
        "side_location": [
            performance_row("Home Edge", home_edges),
            performance_row("Road Edge", road_edges),
        ],
        "scoring": [
            performance_row("High Scoring Environment", high_scoring),
            performance_row("Low Scoring Environment", low_scoring),
        ],
        "history": [
            performance_row("Both Teams 5+ Prior Games", established),
            performance_row("Limited History", limited),
        ],
        "rest": [
            performance_row("Rest Advantage Present", rest_advantage),
            performance_row("Neutral Rest", neutral_rest),
        ],
        "recent": recent_rows,
    }
