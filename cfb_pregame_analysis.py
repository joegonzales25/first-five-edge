"""CFB team comparisons captured from completed games before kickoff."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import tempfile

import pandas as pd
from team_records import football_record
import requests
from football_discipline import discipline, game_penalties

from cfb_data import cfb_game_scope, fetch_espn_fbs_teams, fetch_espn_team_schedule_events, normalize_espn_games

SUMMARY_URL = "https://site.api.espn.com/apis/site/v2/sports/football/college-football/summary"
METRICS = ("points", "passing", "rushing", "points_allowed", "passing_allowed", "rushing_allowed")


def load_analysis_season(season):
    teams = fetch_espn_fbs_teams()
    return normalize_espn_games(fetch_espn_team_schedule_events(season, teams), teams)


def number(value):
    try:
        value = float(str(value).replace(",", ""))
        return value if math.isfinite(value) else None
    except (TypeError, ValueError):
        return None


def summarize(records):
    result = {"games": len(records)}
    for metric in METRICS:
        values = [r[metric] for r in records if r[metric] is not None]
        result[metric] = round(sum(values) / len(values), 2) if values else None
        result[metric + "_games"] = len(values)
    return result


def load_game_stats(game_id):
    game_id = str(game_id)
    if not game_id.isdigit():
        raise ValueError("Invalid ESPN game id")
    cache = Path(os.environ.get("CFB_STATS_CACHE", Path(tempfile.gettempdir()) / "cfb-team-stats"))
    path = cache / f"{game_id}-v3.json"
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            pass
    response = requests.get(SUMMARY_URL, params={"event": game_id}, timeout=15)
    response.raise_for_status()
    payload = response.json()
    stats = {}
    box = payload.get("boxscore") or {}
    sacks = {}
    for team in box.get("players") or []:
        for group in team.get("statistics") or []:
            if group.get("name") == "defensive":
                totals = dict(zip(group.get("keys") or [], group.get("totals") or []))
                sacks[str(team["team"]["id"])] = number(totals.get("sacks"))
    for team in box.get("teams") or []:
        values = {item.get("name"): item.get("displayValue") for item in team.get("statistics") or []}
        _, _, attempts = str(values.get("completionAttempts")).partition("/")
        penalties, _, yards = str(values.get("totalPenaltiesYards")).partition("-")
        stats[str(team["team"]["id"])] = {
            "penalties": number(penalties), "penalty_yards": number(yards),
            "attempts": number(attempts), "carries": number(values.get("rushingAttempts")),
            "turnovers": number(values.get("turnovers")), "sacks": sacks.get(str(team["team"]["id"])),
            "passing": number(values.get("netPassingYards")),
            "rushing": number(values.get("rushingYards")),
        }
    # Cache only complete final boxscores; missing statistics can be retried.
    if len(stats) == 2 and all(all(value is not None for value in row.values()) for row in stats.values()):
        try:
            cache.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(stats, allow_nan=False), encoding="utf-8")
        except OSError:
            pass
    return stats


def eligible_games(games, season, cutoff):
    if games.empty:
        return games
    cutoff = pd.to_datetime(cutoff, utc=True)
    return games[
        (games["season"] == int(season))
        & games["season_type"].isin(["regular", "postseason"])
        & games["completed"].fillna(False).astype(bool)
        & (games["game_date_dt"] + pd.Timedelta(hours=6) < cutoff)
    ].drop_duplicates("game_id")


def matchup(rows, records, participants, target):
    def record(subset):
        outcomes = [r["result"] for r in subset]
        return "-".join(str(outcomes.count(k)) for k in "WLT") if outcomes else None

    def percentage(a, b):
        return f"{100 * a / b:.1f}%" if b else None

    schedule = []
    runs = passes = allowed = made = faced = 0
    turnovers = []
    for r in rows:
        opponents = [g for g in records if g["fbs"] and g["team"] == r["opponent"]
                     and g["opponent"] != r["team"]]
        if opponents:
            schedule.append(sum(g["result"] == "W" for g in opponents) / len(opponents))
        own, opp = r["own"], r["against"]
        # NCAA rush attempts include sacks. Reassign those plays to dropbacks.
        if None not in (own.get("attempts"), own.get("carries"), opp.get("sacks")) and 0 <= opp["sacks"] <= own["carries"]:
            runs += own["carries"] - opp["sacks"]
            passes += own["attempts"] + opp["sacks"]
            allowed += opp["sacks"]
        if None not in (opp.get("attempts"), own.get("sacks")):
            made += own["sacks"]
            faced += opp["attempts"] + own["sacks"]
        if None not in (own.get("turnovers"), opp.get("turnovers")):
            turnovers.append(opp["turnovers"] - own["turnovers"])
    date = pd.to_datetime(target["Scheduled Kickoff"], utc=True).tz_convert("America/New_York").date()
    last = max((r["date"] for r in rows), default=None)
    return {
        "Opponent win %": percentage(sum(schedule), len(schedule)),
        "vs ranked": record(r for r in rows if 1 <= (r["rank"] or 0) <= 25),
        "vs known CFP teams": record(r for r in rows if r["opponent"] in participants),
        "Run %": percentage(runs, runs + passes), "Pass %": percentage(passes, runs + passes),
        "Sacks allowed / dropback": percentage(allowed, passes),
        "Sacks made / dropback": percentage(made, faced),
        "Turnover margin": f"{sum(turnovers):+g} ({len(turnovers)} games)" if turnovers else None,
        "Days since game": (date - pd.Timestamp(last).date()).days if last else None,
    }


def build_analysis(games, stats, season, away, home, cutoff, target=None):
    records = []
    participants = set()
    scope = target.get("Game Scope", "") if target is not None else ""
    if str(scope).startswith("CFP"):
        participants.update((away, home))
    for _, game in eligible_games(games, season, cutoff).iterrows():
        if cfb_game_scope(game).startswith("CFP"):
            participants.update((game["away_team"], game["home_team"]))
        away_score, home_score = number(game.get("away_score")), number(game.get("home_score"))
        if away_score is None or home_score is None:
            continue
        box = stats.get(str(game["game_id"]), {})
        for side, other, scored, allowed in (("away", "home", away_score, home_score), ("home", "away", home_score, away_score)):
            own = box.get(str(game.get(side + "_team_id")), {})
            opponent = box.get(str(game.get(other + "_team_id")), {})
            records.append({
                **game_penalties(own, opponent, nfl=False),
                "own": own, "against": opponent, "rank": number(game.get(other + "_rank")),
                "team": game[side + "_team"], "opponent": game[other + "_team"],
                "fbs": game.get(side + "_classification") == "FBS",
                "venue": "Neutral" if game.get("neutral_site") else "Home" if side == "home" else "Away",
                "date": game["game_date_dt"].tz_convert("America/New_York").date().isoformat(),
                "kickoff": game["game_date_dt"].isoformat(),
                "result": "W" if scored > allowed else "L" if scored < allowed else "T",
                "points": scored, "points_allowed": allowed,
                "passing": number(own.get("passing")), "rushing": number(own.get("rushing")),
                "passing_allowed": number(opponent.get("passing")), "rushing_allowed": number(opponent.get("rushing")),
            })
    teams = {}
    common = {}
    for team in (away, home):
        rows = [r for r in records if r["team"] == team]
        recent = sorted(rows, key=lambda r: r["kickoff"], reverse=True)[:5]
        teams[team] = {**summarize(rows), "discipline": discipline(rows, recent), "last_five": [
            {k: v for k, v in r.items() if k not in ("own", "against", "rank")} for r in recent]}
        teams[team]["record"] = football_record(rows)
        if scope in ("Bowl", "Conference Championship") or str(scope).startswith("CFP"):
            context = matchup(rows, records, participants, target)
            context["Site"] = "Neutral" if target.get("Neutral Site") else "Away" if team == away else "Home"
            teams[team]["playoff"] = context
            for opponent in sorted({r["opponent"] for r in rows}):
                avg = summarize([r for r in rows if r["opponent"] == opponent])
                common.setdefault(opponent, {})[team] = f"{avg['points']:g} / {avg['points_allowed']:g}"
    venue = target.get("Venue") if target is not None else None
    return {
        "venue": venue if isinstance(venue, str) else None,
        "common_opponents": {k: v for k, v in common.items() if len(v) == 2},
        "version": 1, "season": int(season), "as_of": pd.to_datetime(cutoff, utc=True).isoformat(),
        "source": "ESPN", "through": max((r["date"] for r in records), default=None),
        "teams": teams, "league": summarize([r for r in records if r["fbs"]]),
    }


def attach_pregame_analysis(slate, now=None, season_games=None):
    result = slate.copy()
    result["Pregame Analysis"] = None
    cutoff = pd.to_datetime(now or datetime.now(timezone.utc), utc=True)
    pending = result[
        (pd.to_datetime(result["Scheduled Kickoff"], utc=True, errors="coerce") > cutoff)
        & result["Status"].str.lower().isin(["scheduled", "pre-game", "preview"])
    ]
    for season, rows in pending.groupby("Season"):
        games = season_games if season_games is not None else load_analysis_season(int(season))
        eligible = eligible_games(games, season, cutoff)
        failures = []

        def fetch(game_id):
            try:
                return str(game_id), load_game_stats(game_id)
            except (requests.RequestException, ValueError, KeyError):
                failures.append(str(game_id))
                return str(game_id), {}

        with ThreadPoolExecutor(max_workers=6) as pool:
            stats = dict(pool.map(fetch, eligible.get("game_id", pd.Series(dtype=object))))
        if failures:
            print(f"CFB pregame analysis: {len(failures)} boxscores unavailable; missing yards remain unavailable.")
        for index, row in rows.iterrows():
            analysis = build_analysis(games, stats, season, row["Away"], row["Home"], cutoff, row)
            result.at[index, "Pregame Analysis"] = json.dumps(analysis, allow_nan=False)
        try:
            from cfb_challenger import attach_spreads
            attach_spreads(result, rows, eligible, stats, season)
        except (ValueError, TypeError, KeyError, ArithmeticError, RuntimeError) as exc:
            print(f"CFB Challenger spread unavailable: {exc}")
    return result
