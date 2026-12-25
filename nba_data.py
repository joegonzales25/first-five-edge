from datetime import date, timedelta

import pandas as pd
import requests


ESPN_NBA_SCOREBOARD_URL = (
    "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"
)


def date_range_param(start_date: date, end_date: date) -> str:
    return f"{start_date:%Y%m%d}-{end_date:%Y%m%d}"


def fetch_nba_scoreboard(start_date: date, end_date: date, limit: int = 500) -> dict:
    def fetch_dates(dates):
        response = requests.get(
            ESPN_NBA_SCOREBOARD_URL,
            params={"dates": dates, "limit": limit},
            timeout=20,
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload.get("events"), list):
            raise ValueError("ESPN NBA response is missing its events list")
        return payload

    events = {}
    cursor = start_date
    while cursor <= end_date:
        chunk_end = min(cursor + timedelta(days=7), end_date)
        try:
            payloads = [fetch_dates(
                f"{cursor:%Y%m%d}" if cursor == chunk_end
                else date_range_param(cursor, chunk_end)
            )]
        except requests.HTTPError as exc:
            if cursor == chunk_end or exc.response is None or exc.response.status_code != 400:
                raise
            payloads = [fetch_dates(f"{cursor + timedelta(days=offset):%Y%m%d}")
                        for offset in range((chunk_end - cursor).days + 1)]
        for payload in payloads:
            for event in payload["events"]:
                if not event.get("id"):
                    raise ValueError("ESPN NBA event is missing its id")
                events[str(event["id"])] = event
        if chunk_end == end_date:
            break
        # Overlap range boundaries; event IDs prevent double-counting games.
        cursor = chunk_end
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
