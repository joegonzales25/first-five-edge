"""Compact team comparisons from frozen inputs only."""
from html import escape

import streamlit as st

from decision_factors import numeric, unpack
from game_card_comparison import team_label


RATES = {"Prior weight", "Early success gap", "Explosive gap", "Sacks forced", "Sacks allowed",
         "Net sacks", "Effective FG", "Turnovers", "Off. rebounds", "FT / FGA"}
LOWER = {"Points allowed", "Allowed input", "Sacks allowed", "Adjusted defense", "Turnovers",
         "Opp. Effective FG", "Opp. Off. rebounds", "Opp. FT / FGA"}
HIGHER = {"Team rating", "Half rating", "Points scored", "Avg margin", "Recent margin", "Blended rating",
          "Net EPA", "QB EPA", "Early success gap", "Explosive gap", "Sacks forced", "Net sacks",
          "Turnover margin", "Adjusted offense", "Effective FG", "Off. rebounds", "FT / FGA",
          "Opp. Turnovers", "Scoring input"}


def display(label, value):
    if not numeric(value):
        return "&mdash;"
    if label.removeprefix("Opp. ") in RATES:
        return f"{value:.1%}"
    if "EPA" in label:
        return f"{value:.3f}"
    return f"{value:.2f}".rstrip("0").rstrip(".")


def factor_table(row, data, component):
    data = unpack(data)
    rows = []
    for name, values in unpack(data.get("pairs")).items():
        if not isinstance(values, (list, tuple)) or len(values) != 2 or not any(map(numeric, values)):
            continue
        texts = [display(name, v) for v in values]
        best = None
        if all(map(numeric, values)) and texts[0] != texts[1]:
            best = min(values) if name in LOWER else max(values) if name in HIGHER else None
        cells = "".join(f'<td class="{"preferred" if best is not None and v == best else ""}">{t}</td>'
                        for v, t in zip(values, texts))
        rows.append(f"<tr><td>{escape(name)}</td>{cells}</tr>")
    if not rows:
        return ""
    names = [team_label(row.get(side), row.get(side + " Abbreviation")) for side in ("Away", "Home")]
    if names[0] == names[1]:
        names = [str(row.get(side) or side) for side in ("Away", "Home")]
    heads = "".join(f"<th>{escape(name)}</th>" for name in names)
    effects = unpack(data.get("points"))
    impacts = []
    for key, value in effects.items():
        if not numeric(value):
            continue
        if component == "Total":
            text = f"{value:+.2f}"
        elif abs(value) < .005:
            text = "0.00"
        else:
            text = f"{escape(names[int(value > 0)])} +{abs(value):.2f}"
        impacts.append(f"<tr><td>{escape(key)}</td><td colspan='2'>{text}</td></tr>")
    if impacts:
        rows.append("<tr><th>Factor</th><th colspan='2'>Point impact</th></tr>")
        rows.extend(impacts)
    return ('<table class="decision-factors"><thead><tr><th>Factor</th>' + heads +
            '</tr></thead><tbody>' + "".join(rows) + '</tbody></table>')


def render_factors(row, sections):
    for component, data in sections.items():
        html = factor_table(row, data, component)
        if html:
            st.markdown("### " + {"Game": "Game", "Total": "Total", "Half": "First Half"}[component] + " Factors")
            st.html(html)
        elif component != "Half":
            st.caption(f"{component}: no team inputs saved for this projection.")


def render_baseline(row):
    data = unpack(row.get("Decision Factors"))
    render_factors(row, {"Game": data.get("Game"), "Half": row.get("First Half Factors"),
                         "Total": data.get("Total")})


def render_matchup_edges(row):
    st.markdown("### Edge Breakdown")
    for label, key in (("Game", "Side Edge"), ("Scoring", "Scoring Edge"), ("First half", "Early Edge")):
        if row.get(key):
            st.markdown(f"**{label}:** {row[key]}")
