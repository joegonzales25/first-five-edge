import argparse
from datetime import datetime
from zoneinfo import ZoneInfo

from cfb_agent import MODEL_VERSION, build_current_slate
from cfb_model_history import record_cfb_history
from cfb_pregame_analysis import attach_pregame_analysis
from cfb_market import attach_market_context
from market_forward import reconcile_sport_markets


DEFAULT_TIMEZONE = "America/New_York"
DEFAULT_MARKET_VERSION = "0.1.0-test"
DEFAULT_MODEL_VERSION = MODEL_VERSION


def parse_args():
    parser = argparse.ArgumentParser(
        description="Record the current CFB slate snapshot for Edge Detector."
    )
    parser.add_argument(
        "--date",
        help="Slate date in YYYY-MM-DD format. Defaults to today ET.",
    )
    parser.add_argument("--timezone", default=DEFAULT_TIMEZONE)
    parser.add_argument("--market-version", default=DEFAULT_MARKET_VERSION)
    parser.add_argument("--model-version", default=DEFAULT_MODEL_VERSION)
    return parser.parse_args()


def slate_date_for_args(date_value, timezone_name):
    if date_value:
        return datetime.strptime(date_value, "%Y-%m-%d").date()
    return datetime.now(ZoneInfo(timezone_name)).date()


def main():
    args = parse_args()
    slate_date = slate_date_for_args(args.date, args.timezone)
    slate, metadata = build_current_slate(
        today=slate_date,
        slate_date=slate_date,
        days_ahead=0,
    )
    if slate is None or slate.empty:
        reconcile_sport_markets("CFB")
        print(f"No CFB games found for {slate_date}; no snapshot required.")
        return 0
    try:
        slate = attach_pregame_analysis(slate, season_games=metadata.get("season_games"))
    except Exception as exc:
        print(f"CFB pregame comparison unavailable: {exc}")
    slate = attach_market_context(slate)
    counts = record_cfb_history(
        slate,
        slate_date,
        args.market_version,
        args.model_version,
        season_games=metadata.get("season_games"),
    )
    print(
        f"Recorded CFB snapshot for {slate_date}: {len(slate)} games, "
        f"market {args.market_version}, model {args.model_version}, "
        f"counts {counts}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
