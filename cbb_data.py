from datetime import date, datetime, timedelta
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from functools import lru_cache
import time
from zoneinfo import ZoneInfo

import pandas as pd
from team_records import overall_record
import requests


ESPN_CBB_SCOREBOARD_URL = (
    "https://site.api.espn.com/apis/site/v2/sports/basketball/"
    "mens-college-basketball/scoreboard"
)


def load_cbb_team_filter_metadata(slate_date):
    response = requests.get(
        "https://site.web.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/teams",
        params={"groups": 50, "groupType": "conference", "enable": "groups", "limit": 1000},
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()
    sports = payload.get("sports") or []
    leagues = (sports[0].get("leagues") or []) if sports else []
    groups = (leagues[0].get("groups") or []) if leagues else []
    conferences = {}
    for group in groups:
        name = group.get("name")
        for team in group.get("teams") or []:
            if team.get("id") and name:
                conferences[str(team["id"])] = name
    if not conferences:
        raise ValueError("CBB conference directory unavailable")

    rows = []
    events = fetch_cbb_scoreboard(slate_date, slate_date).get("events") or []
    for event in events:
        competition = (event.get("competitions") or [{}])[0]
        row = {"game_id": str(event.get("id") or "")}
        for side in ("away", "home"):
            competitor = competitor_by_side(competition, side)
            team = competitor.get("team") or {}
            row[f"{side}_team_id"] = str(team.get("id") or "")
            row[f"{side}_conference"] = conferences.get(str(team.get("id")))
            rank = pd.to_numeric((competitor.get("curatedRank") or {}).get("current"), errors="coerce")
            row[f"{side}_rank"] = int(rank) if pd.notna(rank) and 1 <= rank <= 25 else None
        rows.append(row)
    return pd.DataFrame(rows), sorted(set(conferences.values()))


def date_range_param(start_date: date, end_date: date) -> str:
    return f"{start_date:%Y%m%d}-{end_date:%Y%m%d}"


def fetch_cbb_dates_param(dates_param: str, limit: int) -> dict:
    response = requests.get(
        ESPN_CBB_SCOREBOARD_URL,
        params={"dates": dates_param, "groups": 50, "limit": limit},
        timeout=20,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload.get("events"), list):
        raise ValueError("ESPN CBB response is missing its events list")
    if len(payload["events"]) >= limit:
        raise ValueError("ESPN CBB daily scoreboard reached its game limit")
    return payload


def history_cache_epoch():
    return int(time.time() // 21600), datetime.now(ZoneInfo("America/New_York")).date() - timedelta(days=2)


@lru_cache(maxsize=256)
def cached_cbb_day(dates_param, limit, epoch):
    return fetch_cbb_dates_param(dates_param, limit)


def fetch_cbb_scoreboard(start_date: date, end_date: date, limit: int = 1000, cache_history=False) -> dict:
    if end_date < start_date:
        raise ValueError("CBB scoreboard end date must not precede start date")

    epoch, cache_before = history_cache_epoch()

    def fetch_day(day):
        if cache_history and day < cache_before:
            return deepcopy(cached_cbb_day(f"{day:%Y%m%d}", limit, epoch))
        return fetch_cbb_dates_param(f"{day:%Y%m%d}", limit)

    if start_date == end_date:
        return fetch_day(start_date)

    # Calendar-year responses truncate Division I history; ranges are rejected.
    # Fetch bounded daily scoreboards instead of silently using partial history.
    days = [start_date + timedelta(days=offset)
            for offset in range((end_date - start_date).days + 1)]

    events_by_id = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        for payload in pool.map(fetch_day, days):
            for event in payload["events"]:
                event_id = event.get("id")
                if not event_id:
                    raise ValueError("ESPN CBB event is missing its id")
                events_by_id[str(event_id)] = event

    return {"events": list(events_by_id.values())}


def filter_cbb_events_by_date(
    events: list[dict],
    start_date: date,
    end_date: date,
) -> list[dict]:
    filtered = []
    for event in events:
        event_time = pd.to_datetime(event.get("date"), errors="coerce", utc=True)
        if pd.isna(event_time):
            continue
        eastern_date = event_time.tz_convert("America/New_York").date()
        if start_date <= eastern_date <= end_date:
            filtered.append(event)
    return filtered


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


def is_neutral_site(competition: dict) -> bool:
    if competition.get("neutralSite") is not None:
        return bool(competition.get("neutralSite"))
    venue = competition.get("venue") or {}
    return bool(venue.get("neutralSite"))


def normalize_cbb_events(events: list[dict]) -> pd.DataFrame:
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
                "game_date": event.get("date"),
                "away_team": team_label(away),
                "away_record": overall_record(away) if status_type.get("state") == "pre" else None,
                "home_record": overall_record(home) if status_type.get("state") == "pre" else None,
                "home_team": team_label(home),
                "away_abbreviation": (away.get("team") or {}).get("abbreviation"),
                "home_abbreviation": (home.get("team") or {}).get("abbreviation"),
                "away_score": parse_score(away),
                "home_score": parse_score(home),
                "neutral_site": is_neutral_site(competition),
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


def cbb_season_start(today: date) -> date:
    season_start_year = today.year if today.month >= 10 else today.year - 1
    return date(season_start_year, 11, 1)


def load_cbb_current_season(
    season: int | None = None,
    today: date | None = None,
    days_ahead: int = 14,
    cache_history: bool = False,
) -> pd.DataFrame:
    today = today or date.today()
    start_date = date(int(season) - 1, 11, 1) if season else cbb_season_start(today)
    end_date = today + timedelta(days=days_ahead)

    if days_ahead == 0:
        target_data = fetch_cbb_scoreboard(today, today, cache_history=cache_history)
        if not target_data.get("events"):
            return pd.DataFrame()

    data = fetch_cbb_scoreboard(start_date, end_date, cache_history=cache_history)
    events = filter_cbb_events_by_date(
        data.get("events", []),
        start_date,
        end_date,
    )
    return normalize_cbb_events(events)
