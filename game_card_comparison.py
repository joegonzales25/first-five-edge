"""Display-only projections and stored sportsbook comparisons for game cards."""

from html import escape, unescape
from datetime import datetime, timezone
import re

from cfb_market import decode_context, number, valid_context
from basketball_boxes import stored_maturity
from model_info import MODEL_NAMES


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


def game_result_state(status):
    status = str(status).strip().lower()
    if status.startswith("final") or status in {"game over", "completed early"}:
        return "Final"
    if (status in {"in progress", "in-progress", "live", "halftime", "half time", "intermission"}
            or re.search(r"\b(?:quarter|qtr|period|half|overtime)\b", status)):
        return "In Progress"
    return "Other"


def result_score(value):
    if isinstance(value, bool):
        return None
    value = number(value)
    return int(value) if value is not None and value >= 0 and value.is_integer() else None


def card_score_line(row, away, home):
    state = game_result_state(row.get("Status"))
    if state == "In Progress":
        return '<div class="comparison-score">In Progress</div>'
    if state != "Final":
        return ""
    away_score, home_score = result_score(row.get("Away Score")), result_score(row.get("Home Score"))
    text = (f"Final: {away} {away_score}, {home} {home_score} | Total: {away_score + home_score}"
            if away_score is not None and home_score is not None else "Final score unavailable")
    return f'<div class="comparison-score">{escape(text)}</div>'


def market_cell_result(row, context, quote, market, projection, away, home):
    """Grade only a frozen pregame projection against its own captured quote."""
    snapshot = context.get("_snapshot") or {}
    locked = snapshot.get("snapshot_status", row.get("Snapshot Status")) == "Locked"
    kickoff = snapshot.get("scheduled_kickoff", row.get("Scheduled Kickoff", row.get("Sort Date")))
    if not locked or not valid_context(context, kickoff, datetime.now(timezone.utc)):
        return None
    final = game_result_state(row.get("Status")) == "Final"
    if market == "Half":
        half_settled = final or row.get("First Half Result") in {"Correct", "Missed", "Push"}
        if not half_settled:
            return None
        away_score = result_score(row.get("Away First Half"))
        home_score = result_score(row.get("Home First Half"))
        frozen = number(context.get("first_half_margin"))
        if frozen is None and row.get("Snapshot Status") == "Locked":
            frozen = number(row.get("First Half Margin"))
        line = number(quote.get("home_first_half_spread"))
    else:
        if not final:
            return None
        away_score = result_score(row.get("Away Score"))
        home_score = result_score(row.get("Home Score"))
        frozen = number(context.get("model_margin" if market == "Game" else "projected_total"))
        line = number(quote.get("home_spread" if market == "Game" else "total"))
    if (projection is None or frozen is None or projection != frozen or line is None
            or away_score is None or home_score is None or (market == "Total" and line <= 0)):
        return None
    difference = projection - line if market == "Total" else projection + line
    if abs(difference) < 1e-9:
        return None
    if market == "Total":
        selection = f"{'Over' if difference > 0 else 'Under'} {points(line)}"
        outcome = home_score + away_score - line
    else:
        selected_line = line if difference > 0 else -line
        selection = f"{home if difference > 0 else away} {selected_line:+g}" if line else f"{home if difference > 0 else away} PK"
        outcome = home_score - away_score + line
    outcome = outcome if difference > 0 else -outcome
    result = "Push" if abs(outcome) < 1e-9 else "Win" if outcome > 0 else "Loss"
    return {"selection": selection, "result": result}


def projection_cell_result(row, context, period, target, away, home):
    """Compare a locked prediction with the result, independent of sportsbook lines."""
    if target is None or row.get("Snapshot Status") in {"Schedule Only", "Not Tracked"}:
        return None
    snapshot = context.get("_snapshot") or {}
    if snapshot.get("snapshot_status", row.get("Snapshot Status")) != "Locked":
        return None
    # Captured forecasts and quote-free Challenger records carry different timestamps.
    if "captured_at" in context or "prediction_as_of" in context:
        kickoff = snapshot.get("scheduled_kickoff") or row.get("Scheduled Kickoff") or row.get("Sort Date")
        captured = context.get("captured_at", context.get("prediction_as_of"))
        if not valid_context({**context, "captured_at": captured}, kickoff, datetime.now(timezone.utc)):
            return None

    state = game_result_state(row.get("Status"))
    if period == "Half":
        if state != "Final" and not (state == "In Progress" and
                                     row.get("First Half Result") in {"Correct", "Missed", "Push"}):
            return None
        field = "First Half"
    else:
        if state != "Final":
            return None
        field = "Score"
    away_score = result_score(row.get(f"Away {field}"))
    home_score = result_score(row.get(f"Home {field}"))
    if away_score is None or home_score is None:
        return None

    # Grade the same precision displayed on the card. A positive margin favors home.
    target = float(points(target))
    if period == "Total":
        if target <= 0:
            return None
        actual = away_score + home_score
        selection = f"Total at least {points(target)}"
    else:
        if target == 0:
            return None
        actual = home_score - away_score if target > 0 else away_score - home_score
        selection = f"{home if target > 0 else away} by at least {points(abs(target))}"
    return {"selection": selection, "result": "Win" if actual >= abs(target) else "Loss"}


def render_comparison_table(row, sport, contexts=None, show_edge=SHOW_MARKET_EDGE_ROW):
    contexts = contexts or {}
    baseline = decode_context(contexts.get("Baseline"))
    challenger = decode_context(contexts.get("Challenger"))
    total_challenger = decode_context(contexts.get("Challenger Total")) or challenger
    row = dict(row)
    snapshot = baseline.get("_snapshot") or total_challenger.get("_snapshot") or {}
    if game_result_state(row.get("Status")) == "Final" and game_result_state(snapshot.get("status")) == "Final":
        for display, field in (("Away Score", "away_score"), ("Home Score", "home_score")):
            if result_score(row.get(display)) is None:
                row[display] = snapshot.get(field)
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
    challenger_total = None
    if not pending:
        challenger_total = number(total_challenger.get("projected_total"))
    if not pending and sport in {"NBA", "WNBA", "CFB"}:
        challenger_margin = number(challenger.get("model_margin"))
    if not pending and sport in {"NFL", "CBB"}:
        challenger_margin = number(challenger.get("model_margin"))
        if challenger_margin is None:
            if saved.get("challenger_status") == "Tracked":
                challenger_margin = number(saved.get("challenger_model_margin"))
            elif row.get("Challenger Status") == "Tracked":
                challenger_margin = number(row.get("Challenger Model Margin"))

    def projection(value):
        if value is None:
            return "&mdash;"
        if value == 0:
            return "Even"
        return f"{escape(home if value > 0 else away)}<br>-{points(abs(value))}"

    def line(team, value):
        return f"{escape(team)}<br>{value:+g}" if value != 0 else f"{escape(team)}<br>PK"

    quotes = [q for q in baseline.get("quotes", []) if isinstance(q, dict)]
    quotes.sort(key=lambda q: str(q.get("book", "")).replace(" ", "").lower() != "draftkings")
    quote = quotes[0] if quotes else {}
    total_quotes = [q for q in total_challenger.get("quotes", []) if isinstance(q, dict)]
    total_quotes.sort(key=lambda q: str(q.get("book", "")).replace(" ", "").lower() != "draftkings")
    total_quote = next((q for q in total_quotes if q.get("book") == quote.get("book")),
                       total_quotes[0] if total_quotes else {})
    if not quote:
        quote = total_quote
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
    spread_grade = total_grade = None
    if sport in {"NBA", "CBB", "WNBA", "NFL", "CFB"} and not pending:
        if challenger_margin is not None:
            if number(challenger.get("model_margin")) is not None:
                spread_grade = stored_maturity(challenger) or stored_maturity(challenger.get("calculation"))
            elif saved.get("challenger_status") == "Tracked":
                spread_grade = stored_maturity(saved.get("challenger_calculation"))
            else:
                spread_grade = stored_maturity(row.get("Challenger Features" if sport == "NFL" else "Challenger Calculation"))
        if challenger_total is not None:
            total_grade = stored_maturity(total_challenger.get("calculation"))
    maturity_note = ""
    if spread_grade or total_grade:
        note = "Challenger letters: data maturity, not confidence."
        if "D" in (spread_grade, total_grade):
            note += " D: experimental tracking only."
        maturity_note = f'<div class="comparison-note">{note}</div>'
    model_name = MODEL_NAMES.get(sport, "Model")
    cells = [
        ("Market", line(home, spread) if spread is not None else "&mdash;",
         line(home, number(quote["home_first_half_spread"])) if number(quote.get("home_first_half_spread")) is not None else "&mdash;",
         points(market_total) if market_total is not None else "&mdash;"),
        (model_name, projection(margin), projection(half), points(total) if total is not None else "&mdash;"),
        ("Challenger", projection(challenger_margin) + (f"<br>({spread_grade})" if spread_grade else ""), "&mdash;",
         (points(challenger_total) + (f"<br>({total_grade})" if total_grade else ""))
         if challenger_total is not None else "&mdash;"),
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
    grading = {
        (model_name, 0): projection_cell_result(row, baseline, "Game", margin, away, home),
        (model_name, 1): projection_cell_result(row, {}, "Half", half, away, home),
        (model_name, 2): projection_cell_result(row, baseline, "Total", total, away, home),
        ("Challenger", 0): projection_cell_result(row, challenger, "Game", challenger_margin, away, home),
        ("Challenger", 2): projection_cell_result(row, total_challenger, "Total", challenger_total, away, home),
    }
    for label, *values in cells:
        display_label = label
        if label == "Challenger":
            display_label = ('<span class="comparison-label-full">Challenger</span>'
                             '<span class="comparison-label-short" aria-hidden="true">Chall.</span>')
        body += f'<tr><th scope="row" aria-label="{label}">{display_label}</th>'
        for index, value in enumerate(values):
            result = grading.get((label, index))
            if result:
                outcome = result["result"]
                detail = f'{escape(result["selection"])} &middot; {outcome}'
                projection_text = unescape(value.replace("<br>", " "))
                accessible = escape(f'{label} {("Game", "Half", "Total")[index]} projection: '
                                    f'{projection_text}. {result["selection"]}: {outcome}')
                body += (f'<td class="comparison-result-{outcome.lower()}" title="{detail}" '
                         f'aria-label="{accessible}" data-result="{outcome}">{value}</td>')
            else:
                body += f"<td>{value}</td>"
        body += "</tr>"
    source = ""
    if quote:
        source = f'<div class="comparison-note">{escape(str(quote.get("book", "Stored market")))} | Stored pregame line</div>'
    return f'''<div class="card-comparison">
<div class="comparison-winner">Projected Winner: <strong>{winner}{grade_text if margin not in (None, 0) else ''}</strong></div>
{card_score_line(row, away, home)}
<table aria-label="{escape(sport)} projections and stored market lines">
<colgroup><col style="width:28%"><col style="width:24%"><col style="width:24%"><col style="width:24%"></colgroup>
<thead><tr><th scope="col"></th><th scope="col" title="Full-game spread">Game</th><th scope="col" title="First-half spread">Half</th><th scope="col" title="Full-game total">Total</th></tr></thead>
<tbody>{body}</tbody></table>{source}{maturity_note}
<div class="comparison-note">Green: projection met or exceeded. Red: fell short.</div></div>'''
