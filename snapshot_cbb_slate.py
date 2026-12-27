import argparse
from datetime import datetime
from zoneinfo import ZoneInfo

from cbb_agent import build_current_slate
from cbb_model_history import record_cbb_history, load_cbb_history, is_snapshot_eligible
from cbb_data import load_cbb_team_filter_metadata
from cbb_game_history import attach_cbb_game_history
from cfb_market import attach_market_context
from market_forward import reconcile_sport_markets


DEFAULT_TIMEZONE = "America/New_York"
DEFAULT_MARKET_VERSION = "0.1.0-test"
DEFAULT_MODEL_VERSION = "0.1.0-test"


def parse_args():
    parser = argparse.ArgumentParser(
        description="Record the current CBB slate snapshot for Edge Detector."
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
    parser.add_argument(
        "--market-version",
        default=DEFAULT_MARKET_VERSION,
        help=f"CBB market release. Defaults to {DEFAULT_MARKET_VERSION}.",
    )
    parser.add_argument(
        "--model-version",
        default=DEFAULT_MODEL_VERSION,
        help=f"CBB model baseline. Defaults to {DEFAULT_MODEL_VERSION}.",
    )
    return parser.parse_args()


def slate_date_for_args(date_value, timezone_name):
    if date_value:
        return datetime.strptime(date_value, "%Y-%m-%d").date()

    return datetime.now(ZoneInfo(timezone_name)).date()


def add_card_details(slate, slate_date, args):
    # Only newly recorded picks need team schedules. Never refresh locked context.
    saved = load_cbb_history(args.model_version, args.market_version, slate_date=slate_date)
    known = {str(row["game_id"]) for row in saved}
    fresh = slate[slate.apply(is_snapshot_eligible, axis=1) & ~slate["Game ID"].astype(str).isin(known)]
    if fresh.empty:
        return slate
    metadata, _ = load_cbb_team_filter_metadata(slate_date)
    if metadata.empty:
        return slate
    details = attach_cbb_game_history(fresh, metadata)
    info = metadata.drop_duplicates("game_id").set_index("game_id")
    result = slate.copy()
    for side in ("Away", "Home"):
        result[f"{side} Last 5 Results"] = details[f"{side} Last 5 Results"]
        for field in ("Conference", "Rank"):
            key = f"{side} {field}"
            result[key] = result["Game ID"].astype(str).map(info[key.lower().replace(" ", "_")])
    return result


def main():
    args = parse_args()
    slate_date = slate_date_for_args(args.date, args.timezone)
    slate, _ = build_current_slate(slate_date=slate_date, collect_boxes=True)

    if slate is None or slate.empty:
        reconcile_sport_markets("CBB")
        print(f"No CBB games found for {slate_date}.")
        return 0

    try:
        slate = add_card_details(slate, slate_date, args)
    except Exception as exc:
        print(f"CBB display metadata unavailable: {type(exc).__name__}")
    slate = attach_market_context(slate, sport="CBB")
    counts = record_cbb_history(
        slate,
        slate_date,
        args.market_version,
        args.model_version,
    )
    print(
        f"Recorded CBB snapshot for {slate_date}: "
        f"{len(slate)} games, market {args.market_version}, "
        f"model {args.model_version}, counts {counts}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
