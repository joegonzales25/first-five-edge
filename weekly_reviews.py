"""Deterministic weekly review notes from the same tables as the CSV exports."""
import pandas as pd

from model_info import MODEL_NAMES
from projection_reporting import GROUP, SPORTS


def label(value):
    if pd.isna(value):
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).replace("\n", " ").replace("\r", " ").replace("|", "/").replace("<", "&lt;")


def cohort(row):
    scope = row.get("Game Scope", row.get(f"{row['Sport']} Scope"))
    version = row.get("Model")
    name = "Challenger" if row["Model Track"] == "Challenger" else MODEL_NAMES[row["Sport"]]
    parts = [name, version, scope, row.get("Season"), row.get("Half Version")]
    if label(row.get("Market Version")):
        parts.append(f"(release {label(row['Market Version'])})")
    return " ".join(label(v) for v in parts if label(v))


def record(wins, losses):
    n = wins + losses
    return f"{wins}-{losses} ({wins / n:.1%})" if n else "No decisions"


def trend_key(row):
    return tuple(label(row[k]) for k in GROUP)


def sport_review(sport, dates, windows, detail, health):
    model = MODEL_NAMES[sport]
    performance, market, matched = windows["period"]
    rows = performance.loc[performance["Sport"].eq(sport)].to_dict("records")
    games = detail.loc[detail["Sport"].eq(sport)]
    status = health.get(sport, {})
    warnings = []
    if str(status.get("Read Status", "")).startswith("Unavailable"):
        warnings.append("History unavailable; investigate collection before evaluating results.")
    if status.get("Duplicate Identity Warning"):
        warnings.append("Ambiguous duplicate records excluded.")
    if status.get("Overdue Pending Rows"):
        warnings.append(f"{status['Overdue Pending Rows']} overdue rows in stored history.")
    count = games["Game ID"].nunique()
    bluf = f"{count} game{'s' if count != 1 else ''} with graded projections." if count else "No graded projections this week."
    baseline = [r for r in rows if r["Model Track"] == "Baseline" and r["Component"] == "Game"]
    if baseline:
        main = max(baseline, key=lambda r: r["Graded"])
        bluf += (f" {cohort(main)} margin targets: {record(main['Hits'], main['Misses'])}; "
                 f"MAE {main['MAE']:.2f} points.")
    lines = [f"## {sport} | {model}", dates, f"**BLUF:** {bluf}", *warnings,
             "### Model Performance"]
    trends = {}
    for window in ("rolling_30", "season"):
        table = windows[window][0]
        trends[window] = {trend_key(r): f"{r['MAE']:.2f} (n={r['Graded']})"
                          for r in table.loc[table["Sport"].eq(sport)].to_dict("records")}
    if rows:
        table = ["| Model | Target | Hits-misses | Winner/leader | MAE | Bias | 30-day MAE | Season MAE |",
                 "|---|---|---|---|---|---|---|---|"]
        for r in rows:
            key = trend_key(r)
            win = f"{r['Winner %']:.1f}% (n={r['Winner Graded']})" if r["Winner Graded"] else "N/A"
            table.append(f"| {cohort(r)} | {r['Component']} | {record(r['Hits'], r['Misses'])} | "
                         f"{win} | {r['MAE']:.2f} | {r['Bias']:+.2f} | "
                         f"{trends['rolling_30'].get(key, 'N/A')} | {trends['season'].get(key, 'N/A')} |")
        lines.append("\n".join(table))
        lines.append("MAE is average absolute error in points. Bias is projected minus actual; margins use home minus away.")
    else:
        lines.append("No settled targets.")
    lines.append("### Selected teams")
    teams = games.dropna(subset=["Projected Team"])
    for _, group in teams.groupby(GROUP, dropna=False):
        r = group.iloc[0]
        results = []
        for team, picks in group.groupby("Projected Team"):
            hits = int(picks["Target Result"].eq("Win").sum())
            results.append(f"{label(team)} {record(hits, len(picks) - hits)}")
        lines.append(f"- {cohort(r)} {r['Component']} margin: " + "; ".join(results))
    if teams.empty:
        lines.append("No graded team projections.")

    lines.append("### Model vs Market")
    quotes = market.loc[market["Sport"].eq(sport)]
    decisions = []
    for r in quotes.to_dict("records"):
        units = f"; {r['Net Units']:+.2f} units" if r.get("Priced Settled", 0) else ""
        maturity = label(r.get("Challenger Maturity"))
        if r["Model Track"] == "Baseline" and r["Wins"] + r["Losses"]:
            decisions.append(r)
        lines.append(f"- {cohort(r)} {r['Market']}{' ' + maturity if maturity else ''}: {record(r['Wins'], r['Losses'])}; "
                     f"{r['Pushes']} pushes, {r['Pending']} pending{units}.")
    if quotes.empty:
        lines.append("No stored market comparisons.")

    lines.append("### Model vs Challenger")
    pairs = matched.loc[matched["Sport"].eq(sport)]
    comparisons = []
    keys = ["Component", "Season", "Game Scope", "Baseline Version", "Market Version", "Matched Challenger Version"]
    for _, pair in pairs.groupby(keys, dropna=False):
        tracks = {r["Model Track"]: r for r in pair.to_dict("records")}
        base, test = tracks["Baseline"], tracks["Challenger"]
        gap = test["MAE"] - base["MAE"]
        comparisons.append((base["Graded"], gap, base, test))
        lines.append(f"- {base['Component']} (n={base['Graded']}): {cohort(base)} MAE {base['MAE']:.2f}, "
                     f"Challenger {label(test['Model'])} MAE {test['MAE']:.2f}.")
    if not comparisons:
        lines.append("No comparable settled pairs.")
    if warnings:
        action = "Investigate collection and settlement before drawing conclusions."
    elif comparisons:
        n, gap, base, test = max(comparisons, key=lambda item: (item[0], abs(item[1])))
        focus = f"{cohort(base)} vs Challenger {label(test['Model'])}, {base['Component']} (n={n})"
        if gap > 0:
            action = (f"{focus}: Challenger MAE was {gap:.2f} points higher. Review its largest misses "
                      f"and check whether its {test['Bias']:+.2f} bias persists.")
        elif gap < 0:
            action = (f"{focus}: Challenger MAE was {-gap:.2f} points lower. "
                      "Check whether that advantage repeats on new games.")
        else:
            action = f"{focus}: equal MAE. Continue matched tracking."
    elif rows:
        action = "Check Challenger coverage and wait for matched results."
    else:
        action = "No model conclusion; confirm slate and snapshot coverage."
    lines.extend(["### Recommendation", action])
    benchmark = "No settled baseline market decisions."
    if decisions:
        r = max(decisions, key=lambda item: item["Wins"] + item["Losses"])
        benchmark = f"{cohort(r)} vs market ({r['Market']}): {record(r['Wins'], r['Losses'])}."
    return "\n\n".join(lines), f"- **{sport}:** {bluf} {benchmark} {' '.join(warnings)} {action}"


def weekly_reviews(start, end, windows, detail, health):
    dates = f"{start} through {end} (ET)"
    status = {r.get("Sport"): r for r in health}
    files = {}
    executive = ["## Consolidated Executive Summary", dates,
                 "Each sport is evaluated separately. Highlights use the largest weekly game cohort "
                 "and largest matched sample. Lower MAE is better; lower targets can inflate hit rates."]
    for sport in SPORTS:
        review, highlight = sport_review(sport, dates, windows, detail, status)
        files[f"review_{sport.lower()}.md"] = review
        executive.append(highlight)
    executive.append("Review these findings against the next completed week. Small samples are inconclusive. "
                     "No automatic changes to model weights or promotions.")
    files["executive_summary.md"] = "\n\n".join(executive)
    return files
