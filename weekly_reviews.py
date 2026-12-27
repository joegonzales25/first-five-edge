"""Deterministic weekly review notes from the same tables as the CSV exports."""
import json

import pandas as pd

from model_info import MODEL_NAMES
from decision_factors import challenger, numeric, unpack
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


GAME_KEYS = ["Sport", "Game ID", "Slate", "Baseline Version", "Market Version"]


def football_penalties(primary):
    """One row per team per locked game/release, not per signal or quote."""
    columns = GAME_KEYS + ["Game", "Game Scope", "Team", "Opponent", "As Of", "Games", "Eligible",
                           "Penalties/game", "Yards/game", "Net penalties/game", "Net yards/game",
                           "Paired games", "Penalties/100 plays", "Pace games", "Last 5 games",
                           "Last 5 penalties/game", "Last 5 yards/game", "Yards/game vs matchup"]
    selected = primary.loc[primary["Sport"].isin(["NFL", "CFB"]) & primary["Model Track"].eq("Baseline")
                           & primary["Market"].isin(["Side", "Full Game"])]
    rows = []
    for r in selected.drop_duplicates(GAME_KEYS, keep=False).to_dict("records"):
        try:
            raw = json.loads(r["Snapshot Context"]).get("pregame_analysis")
            analysis = json.loads(raw) if isinstance(raw, str) else raw
        except (ValueError, TypeError, AttributeError):
            analysis = None
        teams = analysis.get("teams") if isinstance(analysis, dict) else None
        for side, other in (("Away", "Home"), ("Home", "Away")):
            def profile(key):
                team = teams.get(r[key]) if isinstance(teams, dict) else None
                data = team.get("discipline") if isinstance(team, dict) else None
                return data if isinstance(data, dict) else {}

            own, opponent = profile(side), profile(other)
            gap = None
            if all(isinstance(p.get("yards"), (int, float)) for p in (own, opponent)):
                gap = round(own["yards"] - opponent["yards"], 2)
            rows.append({**r, "Team": r[side], "Opponent": r[other],
                         "As Of": analysis.get("as_of") if isinstance(analysis, dict) else None,
                         "Games": own.get("games"), "Eligible": own.get("eligible"),
                         "Penalties/game": own.get("penalties"), "Yards/game": own.get("yards"),
                         "Net penalties/game": own.get("net_penalties"), "Net yards/game": own.get("net_yards"),
                         "Paired games": own.get("paired_games"), "Penalties/100 plays": own.get("per_100"),
                         "Pace games": own.get("pace_games"), "Last 5 games": own.get("last_games"),
                         "Last 5 penalties/game": own.get("last_penalties"), "Last 5 yards/game": own.get("last_yards"),
                         "Yards/game vs matchup": gap})
    return pd.DataFrame(rows, columns=columns)


def discipline_review(games, penalties):
    lines = ["### Team Discipline"]
    covered = penalties.dropna(subset=["Yards/game vs matchup"])
    lines.append(f"Pregame penalty data for both teams: {len(covered)//2} of {len(penalties)//2} games.")
    if covered.empty:
        return lines
    lines.append("Margin targets by projected team's prior penalty yards/game relative to its opponent. "
                 "Descriptive only; these are not penalties incurred in the projected game.")
    picks = games.loc[games["Component"].eq("Game")]
    if picks.empty:
        return lines + ["No settled margin projections."]
    paired = picks.merge(covered[GAME_KEYS + ["Team", "Yards/game vs matchup"]],
                         left_on=GAME_KEYS + ["Projected Team"], right_on=GAME_KEYS + ["Team"])
    for _, group in paired.groupby(GROUP, dropna=False):
        gap = group["Yards/game vs matchup"]
        stats = []
        for name, mask in (("fewer", gap < 0), ("equal", gap == 0), ("more", gap > 0)):
            subset = group.loc[mask]
            if not subset.empty:
                hits = int(subset["Target Result"].eq("Win").sum())
                stats.append(f"{name}: {record(hits, len(subset)-hits)}, MAE {subset['Absolute Error'].mean():.2f}")
        lines.append(f"- {cohort(group.iloc[0])}: " + "; ".join(stats))
    return lines


def factor_evaluation(detail):
    """Only use complete contribution sets that reconcile to the graded forecast."""
    columns = GROUP + ["Game ID", "Slate", "Game", "Projection", "Actual", "Target Result",
                       "Absolute Error", "Bias", "Factor", "Points", "Direction"]
    rows = []
    for row in detail.to_dict("records"):
        component = row["Component"]
        if row["Model Track"] == "Challenger":
            data = challenger(row["Sport"], component, row["Factors"])
        else:
            context = unpack(row["Snapshot Context"])
            data = unpack(context.get("decision_factors"))
            if component == "Half":
                data = unpack(context.get("half_factors"))
            elif row["Sport"] != "CFB":
                data = unpack(data.get(component))
        effects = {k: v for k, v in unpack(data.get("points")).items() if numeric(v)}
        if not effects or abs(sum(effects.values()) - row["Projection"]) > .005001:
            continue
        for name, value in effects.items():
            direction = ("Higher" if value > 0 else "Lower") if component == "Total" else (
                "Home" if value > 0 else "Away")
            rows.append({**row, "Factor": name, "Points": value, "Direction": direction if value else "Neutral"})
    return pd.DataFrame(rows, columns=columns)


def factor_review(games, factors):
    count = len(factors.drop_duplicates(GROUP + ["Game ID", "Slate"]))
    lines = ["### Decision Factors", f"Reconciled point breakdowns: {count} of {len(games)} graded projections."]
    if not count:
        return lines
    lines.append("Results are for the full projection, grouped by factor direction. Positive points favor "
                 "home or raise the total. These associations do not establish a factor's individual accuracy.")
    for _, group in factors.groupby(GROUP, dropna=False):
        first = group.iloc[0]
        table = [f"**{cohort(first)} | {first['Component']}**", "",
                 "| Factor | Direction | Avg pts | Target record | MAE |", "|---|---|---:|---|---:|"]
        for (name, direction), subset in group.groupby(["Factor", "Direction"]):
            hits = int(subset["Target Result"].eq("Win").sum())
            table.append(f"| {label(name)} | {direction} | {subset['Points'].mean():+.2f} | "
                         f"{record(hits, len(subset)-hits)} | {subset['Absolute Error'].mean():.2f} |")
        lines.append("\n".join(table))
    return lines


def sport_review(sport, dates, windows, detail, health, penalties, factors=None):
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

    if factors is not None:
        lines.extend(factor_review(games, factors.loc[factors["Sport"].eq(sport)]))
    if sport in ("NFL", "CFB"):
        lines.extend(discipline_review(games, penalties.loc[penalties["Sport"].eq(sport)]))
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


def weekly_reviews(start, end, windows, detail, health, penalties, factors=None):
    dates = f"{start} through {end} (ET)"
    status = {r.get("Sport"): r for r in health}
    files = {}
    executive = ["## Consolidated Executive Summary", dates,
                 "Each sport is evaluated separately. Highlights use the largest weekly game cohort "
                 "and largest matched sample. Lower MAE is better; lower targets can inflate hit rates."]
    for sport in SPORTS:
        review, highlight = sport_review(sport, dates, windows, detail, status, penalties, factors)
        files[f"review_{sport.lower()}.md"] = review
        executive.append(highlight)
    executive.append("Review these findings against the next completed week. Small samples are inconclusive. "
                     "No automatic changes to model weights or promotions.")
    files["executive_summary.md"] = "\n\n".join(executive)
    return files
