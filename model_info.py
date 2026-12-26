"""Sidebar documentation of deployed model inputs, not prediction logic."""

from challenger_totals import SETTINGS, VERSION as TOTAL_VERSION
from cbb_challenger import VERSION as CBB_SPREAD_VERSION
from nfl_challenger import CHALLENGER_MODEL_VERSION as NFL_SPREAD_VERSION


MODEL_NAMES = {
    "MLB": "Ace", "NFL": "QB1", "NBA": "PG1", "CBB": "MAD1",
    "CFB": "BCS1", "WNBA": "WNBA1",
}

# Descriptions follow the sport agents and their calculation helpers.
BASKETBALL_FACTORS = (
    "Side: team points scored and allowed relative to the league, season scoring "
    "margin, recent scoring margins, home court, and rest-day differential. "
    "Total: each offense's scoring average paired with the opposing defense's "
    "points allowed, blended with league scoring and recent game totals. "
    "Recent totals are a scoring-context proxy, not measured possessions or pace."
)
MODEL_DETAILS = {
    "MLB": {
        "scope": "First-inning NRFI/YRFI, first-five-inning side, and full-game side signals.",
        "factors": (
            "First inning: starter and team first-inning run rates, starter first-inning "
            "ERA/WHIP, and sample-size checks. F5: starter and offensive pillar agreement "
            "and separation. Starter pillar: ERA, WHIP, innings, strikeouts, and first-inning "
            "metrics. Offense pillar: team offense score, runs per game, and first-inning "
            "scoring. Full game adds bullpen performance and recent workload to starter "
            "and offense pillars, with agreement requirements."
        ),
        "limitations": (
            "Rule-based scores and confidence grades are not calibrated win probabilities "
            "or projected run margins. Missing probable pitchers and small first-inning "
            "samples can restrict signals. No independent Challenger is currently deployed."
        ),
        "kaizen": "Validate first-inning sample gates and starter/offense/bullpen contributions separately using locked forward results.",
    },
    "NFL": {
        "scope": "Full-game winner/margin and total projections; early-game context is separate from an independently tested halftime model.",
        "factors": (
            "Side: points scored and allowed relative to league scoring, season scoring "
            "margin, recent four-game margins, home field, and rest differential. "
            "Total: offense scoring averages paired with opposing points allowed, "
            "blended 72% matchup scoring and 28% league scoring."
        ),
        "limitations": (
            "QB1 does not directly adjust for injuries, quarterback availability, weather, "
            "or play-by-play efficiency. Displayed weather is context, not a QB1 projection "
            "input. Challenger feature coverage must be complete before a spread forecast "
            "is available. Grades are not cover probabilities."
        ),
        "kaizen": "Measure total bias, weather sensitivity, and matched QB1/Challenger spread results before changing weights.",
    },
    "NBA": {
        "scope": "Full-game winner/margin and total projections; no independent first-half forecast.",
        "factors": BASKETBALL_FACTORS,
        "limitations": "No player-level injury, starting-lineup, possession-efficiency, or measured-pace adjustment. Small histories restrict confidence; grades are not cover probabilities.",
        "kaizen": "Track total bias and performance by rest situation; evaluate opponent-adjusted Challenger totals on new games.",
    },
    "CBB": {
        "scope": "Men's college basketball full-game winner/margin and total projections; no independent first-half forecast.",
        "factors": BASKETBALL_FACTORS + " Neutral sites remove the home-court adjustment and cap A confidence to B.",
        "limitations": "Baseline ratings do not jointly adjust for strength of opponents. No player availability or possession-efficiency model. Early-season and low-division schedule coverage remain limitations.",
        "kaizen": "Compare MAD1 and the opponent-adjusted spread Challenger on identical captured lines; monitor early-season coverage and total bias.",
    },
    "CFB": {
        "scope": "Full-game team side and total projections; first-half direction is a Watch-capped discovery signal, not an independent model.",
        "factors": (
            "Side: result-updated team ratings, regressed prior-season ratings whose "
            "influence decays through six current-season games, and home field removed "
            "at neutral sites. Rating updates compare actual margins with expected "
            "opponent-rating margins. Total: team scoring and opposing points allowed, "
            "blended 78% matchup scoring and 22% recent league scoring."
        ),
        "limitations": (
            "Unverified injuries, opt-outs, transfers, coaching changes, and quarterback "
            "availability are warnings, not modeled adjustments. No direct sack-rate or "
            "run/pass-percentage input. FBS-FCS matchups, insufficient preseason history, "
            "and fewer than three current-season games remain Watch-capped."
        ),
        "kaizen": "Evaluate bowl versus regular-season bias and large spread disagreements; test opponent and roster context before adding it to BCS1.",
    },
    "WNBA": {
        "scope": "Full-game winner/margin and total projections; early-game views do not supply an independent halftime model.",
        "factors": BASKETBALL_FACTORS,
        "limitations": "Uses WNBA-only results. No player-level injury, lineup, possession-efficiency, or measured-pace adjustment. Limited histories restrict confidence; grades are not cover probabilities.",
        "kaizen": "Accumulate WNBA-only forward results, track rest-related errors, and compare independent Challenger total bias and accuracy.",
    },
    "MLS": {
        "scope": "Regular-season double chance, full-match result, goals environment, and BTTS discovery signals; first half is a placeholder.",
        "factors": (
            "Side: season and recent points per game, goal differential, home field, "
            "and rest differential, with draw-risk and history gates. Goals: team goals "
            "scored paired with opponent goals allowed, recent totals, and league scoring. "
            "BTTS uses both-teams-to-score, clean-sheet, and failed-to-score rates "
            "alongside projected goals."
        ),
        "limitations": "Not an expected-goals or player-availability model. No independent Challenger is currently deployed. Draw risk and limited history constrain signals; grades are not calibrated probabilities.",
        "kaizen": "Evaluate double chance separately from exact results, goals, and BTTS; measure draw handling before expanding scope.",
    },
    "NHL": {
        "scope": "Full-game moneyline direction; goals environment is discovery context and first period is a placeholder.",
        "factors": (
            "Side: goals scored and allowed relative to league scoring, season goal "
            "margin, recent margins, home ice, and rest differential. Goals context "
            "blends both teams' recent game totals with league scoring."
        ),
        "limitations": "No confirmed-goalie, injury, lineup, shot-quality, or expected-goals adjustment. No independent Challenger is currently deployed. Grades are not price-based value or calibrated win probabilities.",
        "kaizen": "Measure errors by rest situation and history depth; validate goalie and shot-quality inputs before proposing a new version.",
    },
}


def challenger_details(sport):
    parts = []
    if sport == "NFL":
        parts.append(
            f"**Spread | {NFL_SPREAD_VERSION}**: Net EPA/play, early-down success, "
            "QB EPA/dropback, sack-rate matchup, and explosive-play rate differences "
            "are required. Optional DVOA, home-field, and rest adjustments contribute "
            "when supplied. Legacy pace/PROE/drive/weather total diagnostics are not "
            "the independent Challenger Total forecast."
        )
    elif sport == "CBB":
        parts.append(
            f"**Spread | {CBB_SPREAD_VERSION}**: Joint opponent-adjusted ratings from "
            "prior current-season final margins, with ridge shrinkage, margins clipped "
            "to +/-35, neutral-aware home court, and capped rest effects. Requires "
            "five prior games and three opponents per team; sportsbook lines are not fitting inputs."
        )
    elif sport in SETTINGS:
        parts.append("**Spread**: No independent Challenger spread model is currently deployed.")
    if sport in SETTINGS:
        minimum = SETTINGS[sport]["minimum_games"]
        parts.append(
            f"**Total | {TOTAL_VERSION}**: Independent opponent-adjusted offense/defense "
            "scoring coefficients, fitted to same-season final scores before the game's "
            "Eastern calendar date. Ridge shrinkage anchors sparse schedules to seasonal "
            f"away/home scoring averages. Requires {minimum} games and three opponents "
            "per team. No baseline projection or sportsbook price is a fitting input. "
            "No confidence grade is assigned; insufficient history leaves it unavailable. "
            "No injury, weather, measured-pace, or possession adjustment is included."
        )
    return "\n\n".join(parts) if parts else "No independent Challenger is currently deployed."


def model_info_markdown(sport, version):
    details = MODEL_DETAILS[sport]
    name = MODEL_NAMES.get(sport, "Baseline")
    return f"""### {name} | {version}

**Model Scope**

{details['scope']}

**Pick Factors**

{details['factors']}

### Challenger

{challenger_details(sport)}

**Limitations**

{details['limitations']} All outputs are informational, not betting advice or a calibrated betting edge.

**Kaizen | Continuous Improvement**

Evaluation priority: {details['kaizen']}

These are evaluation priorities, not deployed features or automatic model updates. Proposed changes need a new version and chronological forward testing. Compare sample size, projection error/bias, and market results where captured quotes exist before promotion. Preserve locked historical predictions. Challenger keeps its name until a promotion is approved.
"""
