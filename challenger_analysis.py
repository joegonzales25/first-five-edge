"""Display saved Challenger projections without recomputing or altering picks."""
import json

import streamlit as st

from cfb_market import decode_context, number
from model_info import MODEL_NAMES


def calculation(raw):
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return {}
    return raw if isinstance(raw, dict) else {}


def qualification(sport):
    if sport == "NFL":
        return "Spread requires all five core features. Both tracks require at least two games against two opponents per team."
    if sport == "CFB":
        return "Spread requires four FBS games against three opponents per team. Totals require four games and three opponents."
    note = "Box-score projections require three prior games against two opponents per team."
    if sport == "CBB":
        note += " The adjusted-margin fallback requires five games and three opponents."
    return note


def render_challenger_summary(row, sport, matches):
    spread, total = {}, {}
    version = None
    for item in matches:
        context = decode_context(item.get("market_context"))
        if context.get("component") == "total":
            total = context
        else:
            spread = context
            version = item.get("track_version")

    saved = row.get("Stored Challenger") or {}
    status = saved.get("challenger_status", row.get("Challenger Status"))
    margin = number(spread.get("model_margin"))
    if margin is None and status == "Tracked":
        margin = number(saved.get("challenger_model_margin", row.get("Challenger Model Margin")))
    baseline = number(row.get("Model Margin"))
    name = MODEL_NAMES[sport]
    if margin is not None:
        winner = row.get("Home") if margin > 0 else row.get("Away")
        st.markdown(f"**Projected winner:** {winner if margin else 'Even'}")
        if baseline and margin:
            agreement = "Agrees" if baseline * margin > 0 else "Disagrees"
            st.caption(f"{agreement} with {name} on winner | Home margin difference: {margin - baseline:+.2f} points")
    else:
        reason = status if isinstance(status, str) and status not in ("Tracked", "") else "No stored pregame projection"
        st.caption(f"Challenger spread unavailable: {reason}.")
    forecast = number(total.get("projected_total"))
    base_total = number(row.get("Projected Total"))
    if forecast is None:
        st.caption("Challenger total unavailable: no stored pregame projection.")
    elif base_total:
        st.caption(f"Total difference vs {name}: {forecast - base_total:+.2f} points")
    if forecast is None or margin is None:
        st.caption(qualification(sport))

    if sport not in ("NBA", "CBB", "WNBA"):
        return
    inputs = calculation(spread.get("calculation")) or calculation(saved.get("challenger_calculation"))
    box = calculation(total.get("calculation"))
    if not inputs and version and box.get("spread_version") == version:
        inputs = box
    metrics = [
        ("Status", status), ("Spread version", version or saved.get("challenger_model_version")),
        ("Home margin", margin), ("Side edge", saved.get("challenger_side_edge")),
        ("Winner confidence", saved.get("challenger_confidence")),
        ("Result", saved.get("challenger_side_result")),
        ("Data maturity", inputs.get("maturity") or spread.get("maturity")),
        ("Away rating", inputs.get("away_rating")), ("Home rating", inputs.get("home_rating")),
        ("Home court", inputs.get("home_court")), ("Rest days (capped)", inputs.get("rest_days_capped")),
        ("Rest weight", inputs.get("rest_weight")), ("Rest adjustment", inputs.get("rest_adjustment")),
        ("Pace", inputs.get("pace")),
    ]
    lines = []
    for label, value in metrics:
        if value is None:
            continue
        text = f"{value:.2f}" if isinstance(value, float) else str(value).replace("|", "/")
        lines.append(f"| {label} | {text} |")
    if lines:
        st.markdown("### Challenger Spread")
        st.markdown("| Metric | Value |\n|---|---|\n" + "\n".join(lines))
    if inputs.get("maturity") == "D":
        st.caption("D: experimental tracking only.")
    if all(isinstance(inputs.get(side), dict) for side in ("away", "home")):
        teams = [inputs["away"], inputs["home"]]
        factors = []
        for label, key in (("Offense", "offense"), ("Defense", "defense"), ("Effective FG", "efg"),
                           ("Turnover rate", "turnovers"), ("Rebound rate", "rebounds"), ("Free throw rate", "free_throws")):
            values = [number(team.get(key)) for team in teams]
            if None not in values:
                factors.append(f"| {label} | {values[0]:.3f} | {values[1]:.3f} |")
        if factors:
            st.markdown(f"| Factor | {row.get('Away')} | {row.get('Home')} |\n|---|---|---|\n" + "\n".join(factors))
