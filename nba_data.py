from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import json
import os
from pathlib import Path

import pandas as pd
from team_records import overall_record
import requests


ESPN_NBA_SCOREBOARD_URL = (
    "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"
)


def date_range_param(start_date: date, end_date: date) -> str:
    return f"{start_date:%Y%m%d}-{end_date:%Y%m%d}"


def fetch_nba_scoreboard(start_date: date, end_date: date, limit: int = 500) -> dict:
    cache = os.environ.get("NBA_SCOREBOARD_CACHE")
    refresh_from = date.today() - timedelta(days=4)

    def completed(items):
        return isinstance(items, list) and items and all(
            isinstance(e, dict) and e.get("id") and ((e.get("status") or {}).get("type") or {}).get("completed")
            for e in items)

    def fetch_day(day):
        path = Path(cache) / f"{day}-{limit}.json" if cache and day < refresh_from else None
        if path and path.is_file():
            try:
                cached = json.loads(path.read_text(encoding="utf-8"))
                if completed(cached):
                    return cached
            except (ValueError, OSError):
                pass
        response = requests.get(ESPN_NBA_SCOREBOARD_URL,
                                params={"dates": f"{day:%Y%m%d}", "limit": limit}, timeout=20)
        response.raise_for_status()
        items = response.json().get("events")
        if not isinstance(items, list):
            raise ValueError("ESPN NBA response is missing its events list")
        if any(not event.get("id") for event in items):
            raise ValueError("ESPN NBA event is missing its id")
        if path and completed(items):
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(items), encoding="utf-8")
            except OSError:
                pass
        return items

    # ESPN rejects ranges. Merge in calendar order even when requests finish out of order.
    days = [start_date + timedelta(days=i) for i in range((end_date - start_date).days + 1)]
    events = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        for items in pool.map(fetch_day, days):
            for event in items:
                events[str(event["id"])] = event
    return {"events": list(events.values())}


def competitor_by_side(competition: dict, side: str) -> dict:
    for competitor in competition.get("competitors", []):
        if competitor.get("homeAway") == side:
            return competitor
    return {}


def team_label(competitor: dict) -> str:
    team = competitor.get("team", {})
    return (
        team.get("displayName")
        or team.get("shortDisplayName")
        or team.get("abbreviation")
    )


def parse_score(competitor: dict):
    score = competitor.get("score")
    if score in [None, ""]:
        return None
    try:
        return int(score)
    except Exception:
        return None


def normalize_nba_events(events: list[dict]) -> pd.DataFrame:
    rows = []
    for event in events:
        competition = (event.get("competitions") or [{}])[0]
        home = competitor_by_side(competition, "home")
        away = competitor_by_side(competition, "away")
        status_type = (event.get("status") or {}).get("type") or {}
        season = event.get("season") or {}
        season_type = season.get("type")

        if season_type not in [None, 2, 3]:
            continue

        rows.append(
            {
                "game_id": event.get("id"),
                "season": season.get("year"),
                "season_type": season_type,
                "neutral_site": bool(competition.get("neutralSite")),
                "game_date": event.get("date"),
                "away_team": team_label(away),
                "away_record": overall_record(away) if status_type.get("state") == "pre" else None,
                "home_record": overall_record(home) if status_type.get("state") == "pre" else None,
                "home_team": team_label(home),
                "away_abbreviation": (away.get("team") or {}).get("abbreviation"),
                "home_abbreviation": (home.get("team") or {}).get("abbreviation"),
                "away_score": parse_score(away),
                "home_score": parse_score(home),
                "completed": bool(status_type.get("completed")),
                "status": status_type.get("description")
                or status_type.get("shortDetail")
                or status_type.get("name"),
            }
        )

    games = pd.DataFrame(rows)
    if games.empty:
        return games

    games["game_date_dt"] = pd.to_datetime(games["game_date"], errors="coerce")
    games = games.dropna(subset=["game_date_dt", "away_team", "home_team"]).copy()
    games["season"] = pd.to_numeric(games["season"], errors="coerce").astype("Int64")
    games = games.sort_values(["game_date_dt", "game_id"]).reset_index(drop=True)
    return add_rest_days(games)


def add_rest_days(games: pd.DataFrame) -> pd.DataFrame:
    games = games.copy()
    last_game_date = {}
    away_rest = []
    home_rest = []

    for _, game in games.iterrows():
        game_day = game["game_date_dt"].date()
        away = game["away_team"]
        home = game["home_team"]

        away_previous = last_game_date.get(away)
        home_previous = last_game_date.get(home)
        away_rest.append((game_day - away_previous).days if away_previous else 0)
        home_rest.append((game_day - home_previous).days if home_previous else 0)

        last_game_date[away] = game_day
        last_game_date[home] = game_day

    games["away_rest"] = away_rest
    games["home_rest"] = home_rest
    return games


def nba_season_start(today: date) -> date:
    season_year = today.year if today.month >= 9 else today.year - 1
    return date(season_year, 10, 1)


def load_nba_current_season(
    season: int | None = None,
    today: date | None = None,
    days_ahead: int = 14,
) -> pd.DataFrame:
    today = today or date.today()
    start_date = date(season, 10, 1) if season else nba_season_start(today)
    end_date = today + timedelta(days=days_ahead)
    data = fetch_nba_scoreboard(start_date, end_date)
    return normalize_nba_events(data.get("events", []))
