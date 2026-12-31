"""Archive daily/weekly monitoring reports and write GitHub artifact bundles."""

import argparse
from pathlib import Path

from daily_reports import bundle_zip, generate_reports


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="monitoring-artifacts")
    args = parser.parse_args()
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)

    def write_backup(bundle):
        name = f"{bundle['kind'].lower()}-{bundle['report_date']}"
        (output / f"{name}.zip").write_bytes(bundle_zip(bundle))
        folder = output / name
        folder.mkdir(exist_ok=True)
        for filename, content in bundle["files"].items():
            (folder / filename).write_text(content, encoding="utf-8")
        print(f"Prepared backup {name}; generated {bundle['generated_at']}", flush=True)

    bundles = generate_reports(on_bundle=write_backup)
    partial = any(bundle["partial"] for bundle in bundles)
    if partial:
        print("Report contains unavailable source histories. See collection_health.csv.")
    return 1 if partial else 0


if __name__ == "__main__":
    raise SystemExit(main())
