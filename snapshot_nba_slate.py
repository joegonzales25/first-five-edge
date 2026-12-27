import argparse
from time import perf_counter
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from nba_agent import build_current_slate
from nba_data import load_nba_current_season, nba_season_start
from nba_model_history import record_nba_history
from cfb_market import attach_market_context
from market_forward import reconcile_sport_markets


DEFAULT_TIMEZONE = "America/New_York"
DEFAULT_MARKET_VERSION = "0.1.0-test"
DEFAULT_MODEL_VERSION = "0.1.0-test"


def parse_args():
    parser = argparse.ArgumentParser(
        description="Record the current NBA slate snapshot for Edge Detector."
    )
    parser.add_argument(
        "--date",
        help="Slate date in YYYY-MM-DD format. Defaults to today in the selected timezone.",
    )
    parser.add_argument(
        "--timezone",
        default=DEFAULT_TIMEZONE,
        help=f"Timezone for slate selection and display. Defaults to {DEFAULT_TIMEZONE}.",
    )
    parser.add_argument("--settlement-lookback-days", type=int, default=3,
                        help="Revisit recent slates for final grading; ignored with --date.")
    parser.add_argument(
        "--market-version",
        default=DEFAULT_MARKET_VERSION,
        help=f"NBA market release. Defaults to {DEFAULT_MARKET_VERSION}.",
    )
    parser.add_argument(
        "--model-version",
        default=DEFAULT_MODEL_VERSION,
        help=f"NBA model baseline. Defaults to {DEFAULT_MODEL_VERSION}.",
    )
    return parser.parse_args()


def slate_date_for_args(date_value, timezone_name):
    if date_value:
        return datetime.strptime(date_value, "%Y-%m-%d").date()

    return datetime.now(ZoneInfo(timezone_name)).date()


def record_slate_date(slate_date, args, games=None):
    slate, _ = build_current_slate(slate_date=slate_date, collect_boxes=True, games=games)

    if slate is None or slate.empty:
        reconcile_sport_markets("NBA")
        print(f"No NBA games found for {slate_date}.")
        return 0

    slate = attach_market_context(slate, sport="NBA")
    counts = record_nba_history(
        slate,
        slate_date,
        args.market_version,
        args.model_version,
    )
    print(
        f"Recorded NBA snapshot for {slate_date}: "
        f"{len(slate)} games, market {args.market_version}, "
        f"model {args.model_version}, counts {counts}."
    )
    return 0


def slate_dates_for_args(args):
    target = slate_date_for_args(args.date, args.timezone)
    return [target] if args.date else [target - timedelta(days=offset)
                                      for offset in range(max(0, args.settlement_lookback_days), -1, -1)]


def main():
    args = parse_args()
    dates = slate_dates_for_args(args)
    seasons = {}
    for slate_date in dates:
        season = nba_season_start(slate_date)
        if season not in seasons:
            start = perf_counter()
            last = max(d for d in dates if nba_season_start(d) == season)
            seasons[season] = load_nba_current_season(today=last, days_ahead=1)
            print(f"NBA season fetch: {len(seasons[season])} games in {perf_counter()-start:.2f}s")
        record_slate_date(slate_date, args, games=seasons[season])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
