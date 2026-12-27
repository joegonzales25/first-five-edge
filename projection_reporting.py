"""Quote-independent results for locked game-card projections."""
import pandas as pd

from cfb_market import number
from game_card_comparison import points, projection_cell_result, result_score

SPORTS = ("NFL", "NBA", "CBB", "CFB", "WNBA")
GROUP = ["Sport", "Model Name", "Model", "Component", "Season", "Game Scope",
         "Baseline Version", "Market Version", "Half Version", "Model Track"]
KEY = ["Sport", "Game ID", "Slate", "Baseline Version", "Market Version", "Component"]
DETAIL = GROUP + ["Game ID", "Slate", "Game", "Challenger Maturity", "Projected Team",
                  "Projection", "Away Score", "Home Score", "Actual", "Target Result",
                  "Winner Correct", "Absolute Error", "Bias"]
COMPONENT = {"Side": "Game", "Full Game": "Game", "Scoring": "Total",
             "Scoring Environment": "Total", "Total": "Total", "First Half": "Half"}


def projection_detail(frame, *, include_sources=False):
    """Input is normalized locked history from daily_reports, not sportsbook observations."""
    rows = []
    if not frame.empty:
        frame = frame.loc[frame["Sport"].isin(SPORTS) & frame["Evaluation Basis"].ne("Market comparison")]
    for r in frame.to_dict("records"):
        period = COMPONENT.get(r["Market"])
        target = number(r.get("Model Projection"))
        # CFB First Half stores the full-game margin, not a halftime forecast.
        if not period or target is None or (period == "Half" and r["Sport"] != "NFL"):
            continue
        scores = "First Half" if period == "Half" else "Score"
        row = {**r, "Snapshot Status": "Locked", "Status": r["Game Status"], "First Half Result": r["Result"]}
        grade = projection_cell_result(row, {}, period, target, r["Away"], r["Home"])
        if not grade:
            continue
        away = result_score(row["Away " + scores])
        home = result_score(row["Home " + scores])
        target = float(points(target))
        total = period == "Total"
        actual = home + away if total else home - away
        rows.append({**r, "Component": period, "Projection": target, "Actual": actual,
                     "Away Score": away, "Home Score": home, "Target Result": grade["result"],
                     "Projected Team": None if total else r["Home"] if target > 0 else r["Away"],
                     "Winner Correct": None if total or actual == 0 else actual * target > 0,
                     "Absolute Error": abs(target - actual), "Bias": target - actual})
    columns = DETAIL + (["Snapshot Context", "Factors"] if include_sources else [])
    return pd.DataFrame(rows, columns=columns).drop_duplicates(KEY + ["Model Track", "Model"], keep=False)


def matched_projections(detail):
    """Pair only like releases and identical settled scores, separately per challenger."""
    groups = []
    keys = KEY + ["Season", "Game Scope", "Away Score", "Home Score"]
    base = detail.loc[detail["Model Track"].eq("Baseline")]
    challengers = detail.loc[detail["Model Track"].eq("Challenger")]
    for version, group in challengers.groupby("Model"):
        pairs = base.merge(group, on=keys, suffixes=("_base", "_test"), validate="one_to_one")
        for suffix in ("_base", "_test"):
            side = pairs[[c if c in keys else c + suffix for c in DETAIL]].copy()
            side.columns = DETAIL
            side["Matched Challenger Version"] = version
            side["Challenger Maturity"] = pairs["Challenger Maturity_test"]
            groups.append(side)
    return pd.concat(groups, ignore_index=True) if groups else pd.DataFrame(columns=DETAIL + ["Matched Challenger Version"])


def performance_summary(detail):
    fields = GROUP + (["Matched Challenger Version"] if "Matched Challenger Version" in detail else [])
    columns = ["Sport", "Model Name", "Component", "Model", "Graded", "Hit %", "Winner %",
               "MAE", "Bias", "Hits", "Misses", "Winner Correct", "Winner Graded", *fields[4:]]
    rows = []
    for key, group in detail.groupby(fields, dropna=False):
        count = len(group)
        hits = int(group["Target Result"].eq("Win").sum())
        winners = group["Winner Correct"].dropna()
        rows.append({**dict(zip(fields, key)), "Graded": count, "Hits": hits, "Misses": count - hits,
                     "Hit %": round(100 * hits / count, 2), "Winner Graded": len(winners),
                     "Winner Correct": int(winners.sum()) if len(winners) else None,
                     "Winner %": round(100 * winners.mean(), 2) if len(winners) else None,
                     "MAE": round(group["Absolute Error"].mean(), 2), "Bias": round(group["Bias"].mean(), 2)})
    return pd.DataFrame(rows, columns=columns)
