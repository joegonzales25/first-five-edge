"""Display-only projections and stored sportsbook comparisons for game cards."""

from html import escape
import re

from cfb_market import decode_context, number


# Temporary presentation switches; prediction and grading pipelines are unchanged.
SHOW_CARD_SIGNAL_BADGES = False
SHOW_MARKET_EDGE_ROW = False


NBA_ABBREVIATIONS = dict(zip(
    ("Atlanta Hawks|Boston Celtics|Brooklyn Nets|Charlotte Hornets|Chicago Bulls|"
     "Cleveland Cavaliers|Dallas Mavericks|Denver Nuggets|Detroit Pistons|Golden State Warriors|"
     "Houston Rockets|Indiana Pacers|Los Angeles Clippers|Los Angeles Lakers|Memphis Grizzlies|"
     "Miami Heat|Milwaukee Bucks|Minnesota Timberwolves|New Orleans Pelicans|New York Knicks|"
     "Oklahoma City Thunder|Orlando Magic|Philadelphia 76ers|Phoenix Suns|Portland Trail Blazers|"
     "Sacramento Kings|San Antonio Spurs|Toronto Raptors|Utah Jazz|Washington Wizards").split("|"),
    "ATL BOS BKN CHA CHI CLE DAL DEN DET GSW HOU IND LAC LAL MEM MIA MIL MIN NOP NYK OKC ORL PHI PHX POR SAC SAS TOR UTA WAS".split(),
))
SCHOOL_ABBREVIATIONS = {
    "Iowa": "IOWA", "Tennessee": "TENN", "Texas": "TEX", "Texas Tech": "TTU",
    "Boise State": "BOIS", "Miami": "MIA", "Miami (OH)": "M-OH",
    "North Carolina": "UNC", "NC State": "NCSU", "Ohio State": "OSU",
    "Michigan State": "MSU", "Penn State": "PSU", "Notre Dame": "ND",
    "San Diego State": "SDSU", "New Mexico": "UNM", "New Mexico State": "NMSU",
    "Jacksonville State": "JVST", "North Dakota State": "NDSU",
    "Oregon State": "ORST", "Washington State": "WSU", "Arizona State": "ASU",
    "North Texas": "UNT", "Wake Forest": "WAKE", "Boston College": "BC",
    "Georgia Tech": "GT", "South Carolina": "SC", "South Florida": "USF",
    "Florida International": "FIU", "Florida Atlantic": "FAU", "James Madison": "JMU",
    "Coastal Carolina": "CCU", "Georgia Southern": "GASO", "Georgia State": "GAST",
    "Louisiana Tech": "LT", "Middle Tennessee": "MTSU", "Western Kentucky": "WKU",
    "Northern Illinois": "NIU", "Central Michigan": "CMU", "UL Monroe": "ULM",
    "Texas A&M": "TAMU", "Oklahoma State": "OKST", "Kansas State": "KSU",
    "Iowa State": "ISU", "Virginia Tech": "VT", "West Virginia": "WVU",
    "Bowling Green": "BGSU", "Old Dominion": "ODU", "Southern Miss": "USM",
}


def team_label(name, supplied=None):
    if isinstance(supplied, str) and supplied.strip():
        return supplied.strip().upper()
    name = str(name or "").strip()
    if name in NBA_ABBREVIATIONS:
        return NBA_ABBREVIATIONS[name]
    if name in SCHOOL_ABBREVIATIONS:
        return SCHOOL_ABBREVIATIONS[name]
    if len(name) <= 5:
        return name.upper()
    words = re.findall(r"[A-Za-z0-9]+", name)
    # Legacy snapshots do not always retain provider abbreviations.
    return ("".join(word[0] for word in words) if len(words) > 1 else name[:4]).upper()


def points(value):
    return f"{value:.2f}".rstrip("0").rstrip(".")


def render_comparison_table(row, sport, contexts=None, show_edge=SHOW_MARKET_EDGE_ROW):
    contexts = contexts or {}
    baseline = decode_context(contexts.get("Baseline"))
    challenger = decode_context(contexts.get("Challenger"))
    parts = str(row.get("Game", "")).split(" @ ", 1)
    away_name = row.get("Away") or (parts[0] if len(parts) == 2 else "Away")
    home_name = row.get("Home") or (parts[1] if len(parts) == 2 else "Home")
    away = team_label(away_name, row.get("Away Abbreviation"))
    home = team_label(home_name, row.get("Home Abbreviation"))
    pending = row.get("Snapshot Status") == "Schedule Only"
    margin = None if pending else number(baseline.get("model_margin", row.get("Model Margin")))
    total = None if pending else number(baseline.get("projected_total", row.get("Projected Total")))
    half = None if pending or sport != "NFL" else number(row.get("First Half Margin"))
    saved = row.get("Stored Challenger")
    saved = saved if isinstance(saved, dict) else {}
    challenger_margin = None
    if not pending and sport in {"NFL", "CBB"}:
        challenger_margin = number(challenger.get("model_margin"))
        if challenger_margin is None:
            if row.get("Challenger Status") == "Tracked":
                challenger_margin = number(row.get("Challenger Model Margin"))
            elif saved.get("challenger_status") == "Tracked":
                challenger_margin = number(saved.get("challenger_model_margin"))

    def projection(value):
        if value is None:
            return "&mdash;"
        if value == 0:
            return "Even"
        return f"{escape(home if value > 0 else away)}<br>by {points(abs(value))}"

    def line(team, value):
        return f"{escape(team)}<br>{value:+g}" if value != 0 else f"{escape(team)}<br>PK"

    quotes = [q for q in baseline.get("quotes", []) if isinstance(q, dict)]
    quotes.sort(key=lambda q: str(q.get("book", "")).replace(" ", "").lower() != "draftkings")
    quote = quotes[0] if quotes else {}
    spread = number(quote.get("home_spread"))
    market_total = number(quote.get("total"))
    market_total = market_total if market_total is not None and market_total > 0 else None
    spread_edge = total_edge = "&mdash;"
    if margin is not None and spread is not None:
        difference = margin + spread
        if abs(difference) > 1e-9:
            spread_edge = line(home, spread) if difference > 0 else line(away, -spread)
    if total is not None and market_total is not None and abs(total - market_total) > 1e-9:
        total_edge = f"{'Over' if total > market_total else 'Under'}<br>{points(market_total)}"
    cells = [
        ("Market", line(home, spread) if spread is not None else "&mdash;", "&mdash;",
         points(market_total) if market_total is not None else "&mdash;"),
        ("Model", projection(margin), projection(half), points(total) if total is not None else "&mdash;"),
        ("Challenger", projection(challenger_margin), "&mdash;", "&mdash;"),
    ]
    if show_edge:
        cells.append(("Edge", spread_edge, "&mdash;", total_edge))
    grade = row.get("Side Confidence", row.get("Confidence"))
    if sport == "CFB" and "Side Confidence" not in row:
        grade = None
    if number(row.get("Model Margin")) != margin:
        grade = None
    grade_text = f" ({escape(grade)})" if isinstance(grade, str) and grade in {"A+", "A", "B", "C"} else ""
    winner = "&mdash;" if margin is None else "Even" if margin == 0 else escape(home if margin > 0 else away)
    body = ""
    for label, *values in cells:
        display_label = label
        if label == "Challenger":
            display_label = ('<span class="comparison-label-full">Challenger</span>'
                             '<span class="comparison-label-short" aria-hidden="true">Chall.</span>')
        body += (f'<tr><th scope="row" aria-label="{label}">{display_label}</th>'
                 + "".join(f"<td>{value}</td>" for value in values) + "</tr>")
    source = ""
    if quote:
        source = f'<div class="comparison-note">{escape(str(quote.get("book", "Stored market")))} | Stored pregame line</div>'
    return f'''<div class="card-comparison">
<div class="comparison-winner">Projected Winner: <strong>{winner}{grade_text if margin not in (None, 0) else ''}</strong></div>
<table aria-label="{escape(sport)} projections and stored market lines">
<colgroup><col style="width:28%"><col style="width:24%"><col style="width:24%"><col style="width:24%"></colgroup>
<thead><tr><th scope="col"></th><th scope="col" title="Full-game spread">Game</th><th scope="col" title="First-half spread">Half</th><th scope="col" title="Full-game total">Total</th></tr></thead>
<tbody>{body}</tbody></table>{source}
<div class="comparison-note">Projection comparison only; not a calibrated betting edge.</div></div>'''
