"""Read stored forecasts for monitoring; never fit models or replace predictions."""

import importlib
from contextlib import closing
import base64
import io
import json
import os
from urllib.parse import quote
import requests
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import zipfile
import zlib

import pandas as pd

from cfb_market import comparison_rows, decode_context, number, forward_rows
from model_info import MODEL_NAMES
from basketball_boxes import stored_maturity
from performance_reporting import market_statistics
from projection_reporting import projection_detail, performance_summary, matched_projections
from weekly_reviews import football_penalties, weekly_reviews, factor_evaluation
from decision_factors import unpack


SPORTS = ("MLB", "NFL", "NBA", "CBB", "CFB", "WNBA", "NHL", "MLS")
SCHEDULED = {"MLB", "NFL", "NBA", "CBB", "CFB", "WNBA"}
SETTLED = {"Correct", "Missed", "Cover", "Miss", "Push"}
ET = ZoneInfo("America/New_York")
FIELDS = [
    "Record ID", "Sport", "Slate", "Season", "Game ID", "Game", "Game Scope", "Data Quality", "Away", "Home",
    "Model Name", "Model Track", "Model", "Baseline Version", "Market Version",
    "Evaluation Basis", "Market", "Pick", "Picked Team", "Confidence", "Challenger Maturity", "Segment",
    "Model Projection", "Market Line", "Book", "Comparison", "Projection Difference",
    "American Odds", "Break-even %", "Result", "Hypothetical Units", "Away Score",
    "Home Score", "Stored Result", "Projection Error", "Projection Bias", "Captured At",
    "Prediction As Of", "Source", "Rule", "Factors", "Snapshot Context", "Settlement Observed At", "Settlement Change",
    "Game Status", "Away First Half", "Home First Half", "Half Version",
]


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def et_date(value):
    parsed = pd.to_datetime(value, utc=True, errors="coerce")
    return parsed.tz_convert(ET).date() if pd.notna(parsed) else None


def slate_day(value):
    parsed = pd.to_datetime(value, errors="coerce")
    return parsed.date() if pd.notna(parsed) else None


def usage_report():
    slug, token = os.getenv("TURSO_ORG_SLUG"), os.getenv("TURSO_PLATFORM_TOKEN")
    if not slug or not token:
        return pd.DataFrame([{"Status": "Not configured"}])
    try:
        response = requests.get(f"https://api.turso.tech/v1/organizations/{quote(slug, safe='')}/usage",
                                headers={"Authorization": f"Bearer {token}"}, timeout=8, allow_redirects=False)
        response.raise_for_status()
        usage = response.json()["organization"]["usage"]
        result = []
        for field, limit in (("rows_read", 500_000_000), ("rows_written", 10_000_000),
                             ("storage_bytes", 5_000_000_000)):
            used = int(usage[field])
            percent = 100 * used / limit
            level = next((f"{p}%+" for p in (95, 85, 70) if percent >= p), "OK")
            result.append({"Resource": field, "Used": used, "Free allowance": limit,
                           "Percent": round(percent, 2), "Status": level})
        return pd.DataFrame(result)
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return pd.DataFrame([{"Status": "Usage unavailable"}])


def read_table(connection, table, sport=None):
    # Table identifiers are internal constants, never user input.
    try:
        cursor = (connection.execute(f"SELECT * FROM {table} WHERE sport=?", (sport,))
                  if sport else connection.execute(f"SELECT * FROM {table}"))
        columns = [item[0] for item in cursor.description]
        return [dict(row) if hasattr(row, "keys") else dict(zip(columns, row)) for row in cursor.fetchall()]
    except Exception as exc:
        if "no such table" in str(exc).lower():
            return []
        raise


def identity(row):
    return json.dumps([row.get(field) for field in (
        "Sport", "Game ID", "Slate", "Baseline Version", "Market Version",
        "Model Track", "Model", "Evaluation Basis", "Market", "Book",
    )], separators=(",", ":"))


def base_row(sport, saved, track="Baseline", version=None):
    game = saved.get("game") or ""
    parts = game.split(" @ ", 1)
    return {
        "Sport": sport, "Slate": saved.get("slate_date"), "Season": saved.get("season") or (str(saved.get("slate_date", ""))[:4] if sport == "MLB" else None),
        "Game ID": str(saved.get("game_id") or game), "Game": game,
        "Game Scope": saved.get("game_scope") or decode_context(saved.get("calculation")).get("game_scope"),
        "Data Quality": saved.get("data_quality"), "Source": saved.get("source"),
        "Away": saved.get("away_team") or (parts[0] if len(parts) == 2 else None),
        "Home": saved.get("home_team") or (parts[1] if len(parts) == 2 else None),
        "Model Name": MODEL_NAMES.get(sport, "Baseline") if track == "Baseline" else "Challenger",
        "Model Track": track, "Model": version or saved.get("model_version"),
        "Baseline Version": saved.get("model_version"), "Market Version": saved.get("market_version"),
        "Prediction As Of": saved.get("created_at"), "Confidence": saved.get("confidence"),
        "Away Score": saved.get("away_score"), "Home Score": saved.get("home_score"),
        "Game Status": saved.get("status"),
        "Factors": saved.get("agent_notes") or saved.get("key_factors"),
        "Snapshot Context": json.dumps({
            **{key: saved.get(key) for key in ("rest_edge", "away_prior_games", "home_prior_games", "pregame_analysis", "weather_context")
               if saved.get(key) is not None},
            **({"decision_factors": unpack(saved.get("decision_factors")) or
                unpack(saved.get("card_context")).get("Decision Factors"),
                "half_factors": unpack(saved.get("first_half_factors"))}
               if track == "Baseline" and (saved.get("decision_factors") or saved.get("first_half_factors")
                                            or saved.get("card_context")) else {})
        }, default=str),
    }


def add_error(row, saved, projection, total=False):
    home, away, predicted = number(saved.get("home_score")), number(saved.get("away_score")), number(projection)
    if str(saved.get("status")).lower() in {"final", "game over", "completed early"} and None not in (home, away, predicted):
        bias = predicted - (home + away if total else home - away)
        row.update({"Projection Error": abs(bias), "Projection Bias": bias})


def model_rows(sport, saved):
    if saved.get("snapshot_status") != "Locked":
        return []
    base = base_row(sport, saved)
    if sport in {"MLB", "CFB"}:
        row = {**base, "Market": saved.get("market"), "Pick": saved.get("pick"),
               "Evaluation Basis": "Stored model result", "Result": saved.get("result") or "Pending",
               "Segment": saved.get("decision_tier") or saved.get("tracking_segment")}
        if sport == "CFB":
            total = saved.get("market") == "Scoring Environment"
            row["Evaluation Basis"] = "Internal scoring baseline" if total else "Halftime leader" if saved.get("market") == "First Half" else "Outright winner"
            row["Model Projection"] = saved.get("projected_total" if total else "model_margin")
            if saved.get("market") != "First Half":
                add_error(row, saved, row["Model Projection"], total)
            if not total:
                row["Picked Team"] = saved.get("pick") if saved.get("pick") in {base["Away"], base["Home"]} else None
        else:
            # MLB stores textual inning/F5/final results, not numeric score forecasts.
            from model_history import grade_history_row
            outcome = saved.get("outcome") or grade_history_row(saved.get("market"), saved.get("pick"), saved.get("result"))
            row["Stored Result"] = saved.get("result")
            row["Result"] = {"Hit": "Correct", "Miss": "Missed", "No Edge": "No Signal"}.get(outcome, outcome or "Pending")
            row["Picked Team"] = saved.get("pick") if saved.get("pick") in {base["Away"], base["Home"]} else None
        return [row]
    signals = [("Side", "side", "predicted_winner", "model_margin", "Outright winner"),
               ("Scoring", "scoring", "scoring_edge", "projected_total", "Internal scoring baseline")]
    if sport == "NHL":
        signals = signals[:1]
    if sport == "MLS":
        signals = [("Double Chance", "double_chance", "double_chance_edge", "model_margin", "Double chance"),
                   ("Full Match", "full_match", "full_match_edge", "model_margin", "Full-match result"),
                   ("Goals", "scoring", "scoring_edge", "projected_total", "Internal scoring baseline"),
                   ("BTTS", "btts", "btts_edge", None, "Both teams to score")]
    result = []
    for market, prefix, pick, projection, basis in signals:
        row = {**base, "Market": market, "Pick": saved.get(pick), "Evaluation Basis": basis,
               "Result": saved.get(prefix + "_result") or "Pending",
               "Segment": saved.get(prefix + "_tracking_segment"),
               "Model Projection": saved.get(projection) if projection else None}
        if row["Segment"] in {"Lean", "Watch"} and saved.get(prefix + "_discovery_pick"):
            row["Pick"] = saved[prefix + "_discovery_pick"]
            row["Result"] = saved.get(prefix + "_discovery_result") or "Pending"
        row["Picked Team"] = row["Pick"] if row["Pick"] in {base["Away"], base["Home"]} else None
        if projection:
            add_error(row, saved, row["Model Projection"], projection == "projected_total")
        result.append(row)
    if sport in {"NFL", "CBB"} and saved.get("challenger_status") == "Tracked":
        row = {**base_row(sport, saved, "Challenger", saved.get("challenger_model_version")),
               "Market": "Side", "Evaluation Basis": "Outright winner",
               "Pick": saved.get("challenger_predicted_winner"), "Picked Team": saved.get("challenger_predicted_winner"),
               "Confidence": saved.get("challenger_confidence"),
               "Challenger Maturity": stored_maturity(saved.get("challenger_features") if sport == "NFL"
                                                     else saved.get("challenger_calculation")),
               "Result": saved.get("challenger_side_result") or "Pending",
               "Model Projection": saved.get("challenger_model_margin"),
               "Prediction As Of": saved.get("challenger_created_at") or saved.get("created_at"),
               "Factors": saved.get("challenger_features") or saved.get("challenger_calculation")}
        add_error(row, saved, row["Model Projection"])
        result.append(row)
    if sport == "NFL" and (saved.get("first_half_pick") or saved.get("first_half_margin") is not None):
        result.append({**base, "Market": "First Half", "Evaluation Basis": "Halftime leader",
                       "Model Projection": saved.get("first_half_margin"), "Half Version": saved.get("first_half_version"),
                       "Away First Half": saved.get("away_first_half"), "Home First Half": saved.get("home_first_half"),
                       "Pick": saved.get("first_half_pick"), "Picked Team": saved.get("first_half_pick"),
                       "Result": saved.get("first_half_result") or "Pending"})
    return result


def market_rows(sport, saved):
    if saved.get("snapshot_status") != "Locked":
        return []
    context = decode_context(saved.get("market_context"))
    row = {"Game": saved.get("game"), "Home": saved.get("home_team"), "Away": saved.get("away_team"),
           "Home Score": saved.get("home_score"), "Away Score": saved.get("away_score"),
           "Status": saved.get("status"), "Snapshot Status": "Locked"}
    result = []
    for comparison in comparison_rows(row, context):
        base = base_row(sport, saved, saved.get("track", "Baseline"), saved.get("track_version"))
        item = {**base, **comparison, "Evaluation Basis": "Market comparison",
                "Pick": comparison["Comparison"], "Confidence": None}
        if sport in {"NBA", "WNBA", "CBB", "NFL", "CFB"} and saved.get("track") == "Challenger":
            item["Challenger Maturity"] = stored_maturity(context) or stored_maturity(context.get("calculation"))
        projection, line = number(item.get("Model Projection")), number(item.get("Market Line"))
        if comparison["Market"] == "Spread" and projection is not None and line is not None:
            item["Picked Team"] = base["Home"] if projection + line > 0 else base["Away"] if projection + line < 0 else None
        add_error(item, saved, projection, comparison["Market"] == "Total")
        result.append(item)
    return result


def collect_sport(sport, *, model_only=False):
    module = importlib.import_module("model_history" if sport == "MLB" else f"{sport.lower()}_model_history")
    connection = module.connect()
    try:
        history = read_table(connection, "model_history" if sport == "MLB" else f"{sport.lower()}_model_history")
        markets = read_table(connection, "market_forward_snapshots", sport) if not model_only and sport in {"NFL", "NBA", "CBB", "CFB", "WNBA"} else []
        totals = read_table(connection, "challenger_total_predictions", sport) if sport in {"NFL", "NBA", "CBB", "CFB", "WNBA"} else []
    finally:
        connection.close()
    if sport == "CFB":
        from cfb_data import apply_history_scopes
        apply_history_scopes(markets + totals, history)
        for row in history:
            row["game_scope"] = row.get("game_scope") or "Unknown"
    if sport == "NFL":
        import nfl_scope
        scopes = {}
        for row in history:
            row["game_scope"] = nfl_scope.scope(row)
            scopes[row["game_id"]] = row["game_scope"]
        for row in markets + totals:
            context = decode_context(row.get("market_context") or row.get("calculation"))
            row["game_scope"] = scopes.get(row["game_id"], context.get("game_scope") or "Unknown")
    seasons = {(r.get("game_id"), r.get("model_version"), r.get("market_version")): r.get("season") for r in history}
    output = [item for row in history for item in model_rows(sport, row)]
    for saved in markets:
        saved["season"] = seasons.get((saved.get("game_id"), saved.get("model_version"), saved.get("market_version")))
        output.extend(market_rows(sport, saved))
    # CFB originally stored baseline quotes per signal, before the shared table.
    if sport == "CFB" and not model_only:
        covered = {(r["Game ID"], r["Baseline Version"], r["Market Version"], r["Market"], r.get("Book")) for r in output if r["Evaluation Basis"] == "Market comparison" and r["Model Track"] == "Baseline"}
        for saved in history:
            for comparison in forward_rows([saved]):
                row = {**base_row(sport, saved), **comparison, "Evaluation Basis": "Market comparison", "Pick": comparison["Comparison"]}
                key = (row["Game ID"], row["Baseline Version"], row["Market Version"], row["Market"], row.get("Book"))
                if key not in covered:
                    projection, line = number(row.get("Model Projection")), number(row.get("Market Line"))
                    if row["Market"] == "Spread" and None not in (projection, line):
                        row["Picked Team"] = row["Home"] if projection + line > 0 else row["Away"] if projection + line < 0 else None
                    add_error(row, saved, projection, row["Market"] == "Total")
                    output.append(row)
                    covered.add(key)
    from challenger_totals import box_side
    for saved in totals:
        if saved.get("snapshot_status") != "Locked":
            continue
        saved["season"] = seasons.get((saved.get("game_id"), saved.get("model_version"), saved.get("market_version")))
        row = {**base_row(sport, saved, "Challenger", saved.get("total_version")),
               "Challenger Maturity": stored_maturity(saved.get("calculation")),
               "Market": "Total", "Evaluation Basis": "Projection error", "Confidence": None,
               "Model Projection": saved.get("projected_total"), "Factors": saved.get("calculation"), "Result": "Pending"}
        add_error(row, saved, saved.get("projected_total"), True)
        if "Projection Error" in row:
            row["Result"] = "Evaluated"
        output.append(row)
        side = box_side(saved)
        if side:
            pick = side["challenger_predicted_winner"]
            margin = side["challenger_model_margin"]
            item = {**base_row(sport, saved, "Challenger", side["challenger_model_version"]),
                    "Challenger Maturity": stored_maturity(side["challenger_calculation"]),
                    "Market": "Full Game" if sport == "CFB" else "Side", "Evaluation Basis": "Outright winner", "Pick": pick,
                    "Picked Team": pick, "Model Projection": margin, "Factors": side["challenger_calculation"],
                    "Result": "Pending"}
            add_error(item, saved, margin)
            if "Projection Error" in item:
                diff = float(saved["home_score"]) - float(saved["away_score"])
                item["Result"] = "Push" if not diff else "Correct" if diff * margin > 0 else "Missed"
            output.append(item)
    health = {"Sport": sport, "History Rows": len(history), "Unverified History Rows": sum(r.get("snapshot_status") not in {"Locked", "Pregame"} for r in history),
              "Older Unlocked Rows": sum(r.get("snapshot_status") == "Pregame" and
                  (slate_day(r.get("slate_date")) or et_date(utc_now())) < et_date(utc_now()) for r in history),
              "Snapshot As Of": max((r.get("updated_at") or r.get("created_at") or "" for r in history), default=""),
              "Collection": "Scheduled" if sport in SCHEDULED else "Manual",
              "Read Status": "OK" if history else "No stored history"}
    return output, health


def collect_all():
    records, health = [], []
    for sport in SPORTS:
        try:
            rows, status = collect_sport(sport)
            records.extend(rows)
            health.append(status)
        except Exception as exc:
            health.append({"Sport": sport, "Read Status": f"Unavailable ({type(exc).__name__})",
                           "Collection": "Scheduled" if sport in SCHEDULED else "Manual"})
    unique, duplicates = {}, set()
    for row in records:
        key = identity(row)
        if key in unique:
            duplicates.add(row["Sport"])
            # Ambiguous identities are excluded rather than silently multiplied.
            unique[key] = None
        else:
            row["Record ID"] = key
            unique[key] = row
    records = [row for row in unique.values() if row is not None]
    for status in health:
        status["Duplicate Identity Warning"] = status["Sport"] in duplicates
    return records, health


def init_report_db(connection):
    connection.execute("""CREATE TABLE IF NOT EXISTS monitoring_settlements (
        record_id TEXT PRIMARY KEY, result TEXT, fingerprint TEXT, observed_at TEXT, change_date TEXT)""")
    connection.execute("""CREATE TABLE IF NOT EXISTS monitoring_reports (
        report_date TEXT NOT NULL, kind TEXT NOT NULL, generated_at TEXT NOT NULL,
        payload TEXT NOT NULL, PRIMARY KEY(report_date, kind))""")
    connection.execute("""CREATE TABLE IF NOT EXISTS monitoring_snapshot_runs (
        sport TEXT NOT NULL, completed_at TEXT NOT NULL, status TEXT NOT NULL, run_url TEXT)""")


def annotate_settlements(connection, records, now, update=False):
    changes = []
    ledger = {r["record_id"]: r for r in read_table(connection, "monitoring_settlements")}
    initialized_sports = {json.loads(key)[0] for key in ledger}
    today = et_date(now)
    for row in records:
        key = row["Record ID"]
        previous = ledger.get(key)
        fingerprint = json.dumps([row.get(f) for f in ("Result", "Away Score", "Home Score", "Hypothetical Units")])
        settled = row.get("Result") in SETTLED | {"Evaluated"}
        changed = settled and ((previous and previous["fingerprint"] != fingerprint) or (previous is None and row["Sport"] in initialized_sports))
        observed = now if changed else previous.get("observed_at") if previous else None
        change_date = str(today) if changed else previous.get("change_date") if previous else None
        row["Settlement Observed At"] = observed
        row["Settlement Change"] = "Correction" if changed and previous and previous["result"] in SETTLED | {"Evaluated"} else "Newly settled" if changed else None
        if change_date == str(today) and not changed:
            row["Settlement Change"] = "Settlement observed"
        if previous is None or previous["fingerprint"] != fingerprint:
            changes.append((key, row.get("Result"), fingerprint, observed, change_date))
    if update:
        _save_settlements(connection, changes)
    return changes


def _save_settlements(connection, changes):
    # Bound remote round trips while staying below SQLite's legacy parameter limit.
    for start in range(0, len(changes), 100):
        batch = changes[start:start + 100]
        placeholders = ",".join(["(?,?,?,?,?)"] * len(batch))
        connection.execute(f"""INSERT INTO monitoring_settlements(record_id,result,fingerprint,observed_at,change_date)
            VALUES {placeholders} ON CONFLICT(record_id) DO UPDATE SET result=excluded.result,
            fingerprint=excluded.fingerprint, observed_at=excluded.observed_at, change_date=excluded.change_date""",
            tuple(value for row in batch for value in row))


def summary(frame, extra=()):
    group_fields = ["Sport", "Season", "Model Track", "Model", "Baseline Version", "Market Version", "Evaluation Basis", "Market", *extra]
    rows = []
    if frame.empty:
        return pd.DataFrame()
    if "Challenger Maturity" in frame and frame["Challenger Maturity"].notna().any():
        group_fields.append("Challenger Maturity")
    for sport in ("NFL", "CFB"):
        if "Game Scope" in frame and frame["Sport"].eq(sport).any():
            label = f"{sport} Scope"
            frame = frame.assign(**{label: frame["Game Scope"].where(frame["Sport"].eq(sport))})
            group_fields.append(label)
    for keys, group in frame.groupby(group_fields, dropna=False):
        results = group["Result"]
        wins = int(results.isin(["Correct", "Cover"]).sum())
        losses = int(results.isin(["Missed", "Miss"]).sum())
        row = dict(zip(group_fields, keys))
        row.update({"Rows": len(group), "Wins": wins, "Losses": losses, "Pushes": int(results.eq("Push").sum()),
                    "Win Rate %": round(100 * wins / (wins + losses), 2) if wins + losses else None,
                    "Pending": int(results.eq("Pending").sum()), "No Signal": int(results.eq("No Signal").sum()),
                    "No Difference": int(results.eq("No Difference").sum()),
                    "Other Results": int((~results.isin(SETTLED | {"Pending", "No Signal", "No Difference", "Evaluated"})).sum()),
                    "MAE": pd.to_numeric(group["Projection Error"], errors="coerce").mean(),
                    "Bias": pd.to_numeric(group["Projection Bias"], errors="coerce").mean()})
        if row["Evaluation Basis"] == "Market comparison":
            stats = market_statistics(group)
            row.update({field: stats[field] for field in ("Priced Settled", "Net Units", "Return %", "Missing Odds")})
        rows.append(row)
    return pd.DataFrame(rows)


def matched_records(frame):
    if frame.empty:
        return frame.copy()
    selected = frame.loc[frame["Evaluation Basis"].eq("Market comparison")].copy()
    if selected.empty:
        return pd.DataFrame(columns=[*FIELDS, "Matched Challenger Version"])
    selected["Book Key"] = selected["Book"].astype("string").fillna("").str.replace(" ", "", regex=False).str.lower()
    keys = ["Sport", "Game ID", "Slate", "Baseline Version", "Market Version", "Market", "Book Key", "Market Line", "Captured At", "Rule"]
    baseline = selected.loc[selected["Model Track"].eq("Baseline")].drop_duplicates(keys, keep=False)
    challengers = selected.loc[selected["Model Track"].eq("Challenger")]
    output = []
    for version, group in challengers.groupby("Model"):
        pairs = baseline.merge(group.drop_duplicates(keys, keep=False), on=keys, suffixes=(" Base", " Challenger"))
        pairs = pairs.loc[pairs["Result Base"].isin(SETTLED) & pairs["Result Challenger"].isin(SETTLED)]
        for _, pair in pairs.iterrows():
            for suffix, track in ((" Base", "Baseline"), (" Challenger", "Challenger")):
                row = {field: pair.get(field + suffix, pair.get(field)) for field in FIELDS}
                row.update({"Model Track": track, "Matched Challenger Version": version})
                row["Challenger Maturity"] = pair.get("Challenger Maturity Challenger")
                output.append(row)
    return pd.DataFrame(output, columns=[*FIELDS, "Matched Challenger Version"])


def csv_text(frame):
    # Prevent formula execution when opening untrusted team/provider text in Excel.
    safe = frame.copy()
    for field in safe.select_dtypes(include=["object", "str"]).columns:
        safe[field] = safe[field].map(lambda value: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value)
    return safe.to_csv(index=False)


def build_bundle(records, health, report_date, kind, now):
    report_date = date.fromisoformat(str(report_date))
    end = report_date - timedelta(days=1)
    if kind == "Weekly":
        end = report_date - timedelta(days=report_date.weekday() + 1)
    start = end if kind == "Daily" else end - timedelta(days=6)
    frame = pd.DataFrame(records).reindex(columns=FIELDS)
    days = pd.to_datetime(frame["Slate"], errors="coerce").dt.date
    primary = frame.loc[days.between(start, end)].copy()
    if kind == "Daily":
        observed = frame["Settlement Observed At"].map(et_date)
        older = frame.loc[(days < start) & observed.eq(report_date)].copy()
        primary = pd.concat([primary, older]).drop_duplicates("Record ID")
    thirty = frame.loc[days.between(end - timedelta(days=29), end)]
    season_rows = frame.loc[days <= end].copy()
    # Choose latest stored season independently per sport. Do not mix season cohorts.
    season_parts = []
    for sport, group in season_rows.groupby("Sport"):
        known = group["Season"].dropna()
        if not known.empty:
            season_parts.append(group.loc[pd.to_numeric(group["Season"], errors="coerce").eq(pd.to_numeric(known, errors="coerce").max())])
    season_frame = pd.concat(season_parts) if season_parts else frame.iloc[:0]
    files = {"combined.csv": csv_text(primary), "collection_health.csv": csv_text(pd.DataFrame(health))}
    if kind == "Weekly":
        files["turso_usage.csv"] = csv_text(usage_report())
        windows = {}
    for label, window in (("period", primary), ("rolling_30", thirty), ("season", season_frame)):
        overview = summary(window)
        files[f"{label}_summary.csv"] = csv_text(overview)
        if kind == "Weekly":
            detail = projection_detail(window, include_sources=label == "period")
            if label == "period":
                factors = factor_evaluation(detail)
                files["decision_factors.csv"] = csv_text(factors)
                detail = detail.drop(columns=["Snapshot Context", "Factors"])
            paired = matched_projections(detail)
            performance = performance_summary(detail)
            challenge = performance_summary(paired)
            files[f"{label}_model_performance.csv"] = csv_text(performance)
            files[f"{label}_model_vs_challenger.csv"] = csv_text(challenge)
            market = (overview.loc[overview["Evaluation Basis"].eq("Market comparison")]
                      if not overview.empty else pd.DataFrame(columns=["Sport", "Evaluation Basis", "Market"]))
            files[f"{label}_model_vs_market.csv"] = csv_text(market)
            windows[label] = performance, market, challenge
            if label == "period":
                period_detail = detail
                files["projection_detail.csv"] = csv_text(detail)
                files["matched_projection_detail.csv"] = csv_text(paired)
        teams = window.loc[window["Picked Team"].notna() & ~window["Picked Team"].isin(["Pass", "No Edge"])]
        files[f"{label}_team_records.csv"] = csv_text(summary(teams, ("Picked Team",)))
        matched = matched_records(window)
        if label == "period":
            files[f"{label}_matched.csv"] = csv_text(matched)
        files[f"{label}_matched_summary.csv"] = csv_text(summary(matched, ("Matched Challenger Version",)))
    for sport in SPORTS:
        files[f"{sport.lower()}.csv"] = csv_text(primary.loc[primary["Sport"].eq(sport)])
    files["review.md"] = f"""# {kind} Model Monitoring

Report date (ET): {report_date}
Slate window (ET): {start} through {end}
Generated (UTC): {now}

Challenger Maturity is the weaker team's pregame sample grade, not confidence. NFL spread and total grades are independent.
NFL summaries separate regular season and playoff rounds. Playoff results alone do not justify promotion.
D is experimental tracking only. Matched summaries use the Challenger grade on both sides.
Blank means no stored maturity; older forecasts are not regraded.

Daily includes older settlements first observed on the report date. Initial ledger setup does not relabel historical finals as newly settled. Later corrections replace the original record, not create a new pick. Weekly uses the last completed Monday-Sunday week. Rolling 30 and season summaries use slate dates, not settlement dates. Season summaries use each sport's latest known stored season (MLB uses the slate calendar year); rows without a season are excluded there, but remain in period and rolling reports.

Model-result grading, market grading, and projection-only evaluation are separate. Team records mean the team actually selected, not every game involving a team; totals have no picked team. Market Line is the home spread for Spread rows. Units assume one unit risked per priced comparison. Win rates exclude pushes, pending and no-signal rows. Market matching requires identical game, baseline/release, component, book, line, quote time and rule, settled on both tracks. Different books are separate comparisons, not independent games.

Coverage warnings concern stored history, not proof of a missing scheduled game. Manual sports, stale snapshots, absent run telemetry and unavailable reads need investigation. A successful job alone does not prove complete slate coverage. Reports never fetch retrospective odds or change models.

"""
    if kind == "Weekly":
        penalties = football_penalties(primary)
        files["football_penalties.csv"] = csv_text(penalties)
        reviews = weekly_reviews(start, end, windows, period_detail, health, penalties, factors)
        files.update(reviews)
        files["review.md"] += WEEKLY_GUIDE + "\n\n" + "\n\n".join(reviews.values())
    else:
        files["review.md"] += """## Review
- BLUF
- Insights
- Picks per team: record and percentage
- Overall results and percentages
- Trends, projection error and bias
- Recommendations: Monitor / Investigate / Test / Propose Promotion
- Revisit last week's recommendations

No automatic weight changes or promotions. Model changes require approval, a new version, and forward testing. Small samples are inconclusive.
"""
    return {"report_date": str(report_date), "kind": kind, "generated_at": now,
            "partial": any(str(row.get("Read Status", "")).startswith("Unavailable") for row in health),
            "start": str(start), "end": str(end), "files": files}


WEEKLY_GUIDE = """
Compare period, rolling_30 and season CSVs:
1. Model Performance: winner accuracy, target hits, MAE and signed bias by version.
2. Model vs Market: sportsbook results, prices and units, separate from target hits.
3. Model vs Challenger: same games, components and scores, without requiring odds.
Check paired sample sizes and error before crediting higher hit rates. Lower targets
are easier to meet. Margin bias is projected minus actual home differential;
total bias is projected minus actual combined score. Winner accuracy excludes ties.
"""


def bundle_zip(bundle):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in bundle["files"].items():
            archive.writestr(name, content)
    return output.getvalue()


def generate_reports(report_date=None, *, on_bundle=None):
    from model_history import connect
    now = utc_now()
    report_date = report_date or et_date(now)
    records, health = collect_all()
    with closing(connect()) as connection:
        init_report_db(connection)
        connection.commit()
        changes = annotate_settlements(connection, records, now)
        runs = read_table(connection, "monitoring_snapshot_runs")
        for item in health:
            sport_runs = [r for r in runs if r["sport"] == item["Sport"]]
            latest = max(sport_runs, key=lambda r: r["completed_at"], default={})
            item.update({"Latest Run": latest.get("completed_at"), "Run Status": latest.get("status", "Not recorded"), "Run URL": latest.get("run_url")})
            successful = [r["completed_at"] for r in sport_runs if r["status"] == "success"]
            item["Last Successful Run"] = max(successful, default=None)
            item["Failed Runs (7 Days)"] = sum(r["status"] == "failure" and
                pd.Timestamp(r["completed_at"]) >= pd.Timestamp(now) - pd.Timedelta(days=7) for r in sport_runs)
            captured = pd.to_datetime(item.get("Snapshot As Of"), utc=True, errors="coerce")
            item["Snapshot Older Than 26 Hours"] = bool(pd.isna(captured) or pd.Timestamp(now) - captured > pd.Timedelta(hours=26))
            item["Overdue Pending Rows"] = sum(r["Sport"] == item["Sport"] and r.get("Result") == "Pending" and
                (slate_day(r.get("Slate")) or report_date) < report_date - timedelta(days=1) for r in records)
            eligible = {r["Game ID"] for r in records if r["Sport"] == item["Sport"] and r["Model Track"] == "Baseline" and r["Slate"] == str(report_date - timedelta(days=1))}
            quoted = {r["Game ID"] for r in records if r["Sport"] == item["Sport"] and r["Evaluation Basis"] == "Market comparison" and r["Slate"] == str(report_date - timedelta(days=1))}
            item["Yesterday Locked Games"] = len(eligible)
            item["Yesterday Games With Quotes"] = len(eligible & quoted)
    # Finish slow computation and artifact writes before opening a Turso write transaction.
    bundles = []
    payloads = []
    for kind in ("Daily", "Weekly"):
        bundle = build_bundle(records, health, report_date, kind, now)
        if on_bundle is not None:
            on_bundle(bundle)
        compressed = zlib.compress(json.dumps(bundle, allow_nan=False).encode("utf-8"))
        payloads.append((str(report_date), kind, now, "zlib:" + base64.b64encode(compressed).decode("ascii")))
        bundles.append(bundle)
    with closing(connect()) as connection:
        _save_settlements(connection, changes)
        for payload in payloads:
            connection.execute("""INSERT INTO monitoring_reports(report_date,kind,generated_at,payload) VALUES(?,?,?,?)
                ON CONFLICT(report_date,kind) DO UPDATE SET generated_at=excluded.generated_at,payload=excluded.payload""",
                payload)
        connection.commit()
    return bundles


def load_archives():
    from model_history import connect
    connection = connect()
    try:
        try:
            cursor = connection.execute("SELECT report_date,kind,generated_at FROM monitoring_reports ORDER BY report_date DESC")
            columns = [c[0] for c in cursor.description]
            return [dict(r) if hasattr(r, "keys") else dict(zip(columns, r)) for r in cursor.fetchall()]
        except Exception as exc:
            if "no such table" in str(exc).lower():
                return []
            raise
    finally:
        connection.close()


def load_archive(report_date, kind):
    from model_history import connect
    connection = connect()
    try:
        row = connection.execute("SELECT payload FROM monitoring_reports WHERE report_date=? AND kind=?", (str(report_date), kind)).fetchone()
        if not row:
            return None
        payload = row["payload"] if hasattr(row, "keys") else row[0]
        if payload.startswith("zlib:"):
            payload = zlib.decompress(base64.b64decode(payload[5:])).decode("utf-8")
        return json.loads(payload)
    finally:
        connection.close()
