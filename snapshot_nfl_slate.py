import argparse
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

from nfl_agent import build_current_slate, load_nfl_schedule
from nfl_challenger import CORE_FEATURES, attach_features, load_feature_file
from nfl_challenger_features import collect_feature_frame, FEATURE_VERSION, FEATURE_SOURCE
from nfl_model_history import record_nfl_history
from cfb_market import attach_market_context
from market_forward import reconcile_sport_markets
from nfl_first_half import load_history as load_half_history, attach_first_half
from nfl_pregame_analysis import load_team_stats, attach_pregame_analysis
from nfl_weather import attach_nfl_weather
from nfl_schedule_store import (
    feature_rows_to_frame,
    load_latest_nfl_features,
    record_nfl_pregame_features,
    sync_nfl_schedule,
)


DEFAULT_TIMEZONE = "America/New_York"
DEFAULT_MARKET_VERSION = "1.2.0-test"
DEFAULT_MODEL_VERSION = "1.0.0"
DEFAULT_LOOKBACK_DAYS = 3
DEFAULT_LOOKAHEAD_DAYS = 8


def parse_args():
    parser = argparse.ArgumentParser(
        description="Record NFL monitored-test snapshots and settle recent games."
    )
    parser.add_argument(
        "--date",
        help="Reference date in YYYY-MM-DD format. Defaults to today ET.",
    )
    parser.add_argument("--timezone", default=DEFAULT_TIMEZONE)
    parser.add_argument("--market-version", default=DEFAULT_MARKET_VERSION)
    parser.add_argument("--model-version", default=DEFAULT_MODEL_VERSION)
    parser.add_argument(
        "--challenger-features",
        default=os.environ.get("NFL_CHALLENGER_FEATURES_PATH"),
        help="Normalized pregame challenger feature CSV keyed by game_id.",
    )
    parser.add_argument(
        "--lookback-days",
        type=int,
        default=DEFAULT_LOOKBACK_DAYS,
    )
    parser.add_argument(
        "--lookahead-days",
        type=int,
        default=DEFAULT_LOOKAHEAD_DAYS,
    )
    return parser.parse_args()


def reference_date(args):
    if args.date:
        return datetime.strptime(args.date, "%Y-%m-%d").date()
    return datetime.now(ZoneInfo(args.timezone)).date()


def season_for_date(target_date):
    return target_date.year if target_date.month >= 3 else target_date.year - 1


def target_weeks(games, target_date, lookback_days, lookahead_days):
    start = pd.Timestamp(target_date - timedelta(days=max(0, lookback_days)))
    end = pd.Timestamp(target_date + timedelta(days=max(0, lookahead_days)))
    active = games[
        games["gameday_dt"].notna()
        & (games["gameday_dt"] >= start)
        & (games["gameday_dt"] <= end)
    ]
    return sorted(
        {
            (int(row["season"]), int(row["week"]))
            for _, row in active.iterrows()
        }
    )


def main():
    args = parse_args()
    target_date = reference_date(args)
    games = load_nfl_schedule()
    sync_nfl_schedule(games, season=season_for_date(target_date))
    if args.challenger_features:
        feature_frame = load_feature_file(args.challenger_features)
        record_nfl_pregame_features(feature_frame)
        games = attach_features(
            games,
            feature_frame,
        )
    else:
        try:
            collected = collect_feature_frame(games)
            counts = record_nfl_pregame_features(
                collected, feature_version=FEATURE_VERSION, source=FEATURE_SOURCE,
            )
            complete = int(collected[list(CORE_FEATURES)].notna().all(axis=1).sum()) if not collected.empty else 0
            print(f"NFL challenger feature collection: {counts}; complete core coverage {complete}/{len(collected)} games.")
        except Exception as exc:
            print(f"NFL challenger collection unavailable: {type(exc).__name__}; retaining stored features.")
        feature_frame = feature_rows_to_frame(
            load_latest_nfl_features(games["game_id"].astype(str).tolist())
        )
        if not feature_frame.empty:
            games = attach_features(games, feature_frame)
    weeks = target_weeks(
        games,
        target_date,
        args.lookback_days,
        args.lookahead_days,
    )
    if not weeks:
        reconcile_sport_markets("NFL")
        print(f"No NFL games near {target_date}.")
        return 0

    totals = {"inserted": 0, "updated": 0, "not_tracked": 0}
    half_history = {}
    team_stats = {}
    for year in sorted({year for year, _ in weeks}):
        try:
            team_stats[year] = load_team_stats(year)
        except Exception as exc:
            print(f"NFL pregame team statistics unavailable for {year}: {type(exc).__name__}")
        try:
            last_week = max(w for y, w in weeks if y == year)
            dates = games.loc[games.season.eq(year) & games.week.le(last_week)
                              & games.game_type.ne("REG"), "gameday"].dropna().astype(str)
            half_history[year] = load_half_history(year, last_week, dates)
        except Exception as exc:
            print(f"NFL first-half data unavailable for {year}: {type(exc).__name__}")
    for season, week in weeks:
        slate, _ = build_current_slate(
            season=season,
            week=week,
            today=target_date,
            games=games,
        )
        if season in half_history:
            slate = attach_first_half(slate, half_history[season])
        if season in team_stats or week > 18:
            slate = attach_pregame_analysis(slate, games, team_stats.get(season, pd.DataFrame()))
        slate = attach_nfl_weather(slate, games)
        slate = attach_market_context(slate, sport="NFL")
        counts = record_nfl_history(
            slate,
            args.market_version,
            args.model_version,
        )
        for key in totals:
            totals[key] += counts.get(key, 0)
        print(
            f"NFL season {season} week {week}: {len(slate)} games, "
            f"counts {counts}."
        )

    print(
        f"NFL snapshot totals for {target_date}: {totals}; "
        f"market {args.market_version}, model {args.model_version}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
