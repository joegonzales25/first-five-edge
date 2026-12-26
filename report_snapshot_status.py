"""Record snapshot workflow outcome without storing logs or credentials."""

import argparse
from contextlib import closing
import os

from daily_reports import SPORTS, init_report_db, utc_now
from model_history import connect


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sport", choices=SPORTS, required=True)
    parser.add_argument("--status", choices=["success", "failure", "cancelled"], required=True)
    args = parser.parse_args()
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    url = f"https://github.com/{repository}/actions/runs/{run_id}" if repository and run_id else None
    with closing(connect()) as connection:
        init_report_db(connection)
        connection.execute("INSERT INTO monitoring_snapshot_runs(sport,completed_at,status,run_url) VALUES(?,?,?,?)",
                           (args.sport, utc_now(), args.status, url))
        connection.commit()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
