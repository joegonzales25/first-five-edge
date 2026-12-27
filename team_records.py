"""Display-only season records captured with the pregame snapshot."""
from html import escape
import json
import re


def overall_record(competitor):
    for entry in competitor.get("records") or []:
        if entry.get("type") == "total" or entry.get("name") == "overall":
            return entry.get("summary")
    return None


def football_record(rows):
    if not rows:
        return None
    results = [row["result"] for row in rows]
    record = f"{results.count('W')}-{results.count('L')}"
    return f"{record}-{results.count('T')}" if "T" in results else record


def card_title_html(title, row):
    away, separator, home = title.partition(" @ ")
    if not separator:
        return escape(title)
    analysis = row.get("Pregame Analysis")
    if isinstance(analysis, str):
        try:
            analysis = json.loads(analysis)
        except ValueError:
            analysis = None
    teams = analysis.get("teams") if isinstance(analysis, dict) else None

    def label(side, name):
        record = row.get(f"{side} Record")
        if isinstance(teams, dict):
            team = teams.get(row.get(side))
            if isinstance(team, dict):
                record = team.get("record", record)
        if not isinstance(record, str) or not re.fullmatch(r"[0-9]+-[0-9]+(?:-[0-9]+)?", record):
            return escape(name)
        return f'{escape(name)}&nbsp;<small>({record})</small>'

    return f"{label('Away', away)} @ {label('Home', home)}"
