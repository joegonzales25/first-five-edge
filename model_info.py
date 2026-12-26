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
    },
    "NBA": {
        "scope": "Full-game winner/margin and total projections; no independent first-half forecast.",
        "factors": BASKETBALL_FACTORS,
        "limitations": "No player-level injury, starting-lineup, possession-efficiency, or measured-pace adjustment. Small histories restrict confidence; grades are not cover probabilities.",
    },
    "CBB": {
        "scope": "Men's college basketball full-game winner/margin and total projections; no independent first-half forecast.",
        "factors": BASKETBALL_FACTORS + " Neutral sites remove the home-court adjustment and cap A confidence to B.",
        "limitations": "Baseline ratings do not jointly adjust for strength of opponents. No player availability or possession-efficiency model. Early-season and low-division schedule coverage remain limitations.",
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
            "availability do not change projections. Unverified traditional bowl picks "
            "are capped at Watch. No direct sack-rate or "
            "run/pass-percentage input. FBS-FCS matchups, insufficient preseason history, "
            "and fewer than three current-season games remain Watch-capped."
        ),
    },
    "WNBA": {
        "scope": "Full-game winner/margin and total projections; early-game views do not supply an independent halftime model.",
        "factors": BASKETBALL_FACTORS,
        "limitations": "Uses WNBA-only results. No player-level injury, lineup, possession-efficiency, or measured-pace adjustment. Limited histories restrict confidence; grades are not cover probabilities.",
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
    },
    "NHL": {
        "scope": "Full-game moneyline direction; goals environment is discovery context and first period is a placeholder.",
        "factors": (
            "Side: goals scored and allowed relative to league scoring, season goal "
            "margin, recent margins, home ice, and rest differential. Goals context "
            "blends both teams' recent game totals with league scoring."
        ),
        "limitations": "No confirmed-goalie, injury, lineup, shot-quality, or expected-goals adjustment. No independent Challenger is currently deployed. Grades are not price-based value or calibrated win probabilities.",
    },
}


def challenger_details(sport):
    parts = []
    if sport in {"NBA", "CBB", "WNBA"}:
        from basketball_boxes import MATURITY, SPREAD, TOTAL
        parts.append(
            f"**Spread | {SPREAD} and Total | {TOTAL}**: Experimental opponent-adjusted points "
            "per 100 estimated possessions, overtime-adjusted pace, effective shooting, turnovers, "
            "offensive rebounding and free throw rates. Spread includes home court and capped rest. "
            "Requires three prior same-season team box scores and two opponents each. No injuries, "
            "travel distance or prices. Uncalibrated. Earlier versions below remain fallbacks."
        )
        parts.append("**Data maturity (games / distinct opponents)**: " +
                     ", ".join(f"{g}: {n}/{o}" for g, n, o in MATURITY) +
                     ". The lower team grade applies. D is experimental tracking only. "
                     "Maturity measures sample size, not confidence or win probability.")
    if sport == "NFL":
        import nfl_maturity
        parts.append(
            f"**Spread | {NFL_SPREAD_VERSION}**: Net EPA/play, early-down success, "
            "QB EPA/dropback, sack-rate matchup, and explosive-play rate differences "
            "are required. Optional DVOA, home-field, and rest adjustments contribute "
            "when supplied. Legacy pace/PROE/drive/weather total diagnostics are not "
            "the independent Challenger Total forecast."
        )
        parts.append("Playoffs carry forward this season's results, including completed playoff rounds. "
                     "Neutral sites have no home-field adjustment.\n\n"
                     "**Spread maturity | Last five games**\n\n"
                     "Grade | Games | Opp. | Plays/unit | Early/unit | QB drops\n"
                     "---|---|---|---|---|---\n" +
                     "\n".join(" | ".join(map(str, level)) for level in nfl_maturity.SPREAD_LEVELS))
        parts.append("**Total maturity | Season games / distinct opponents**: " +
                     ", ".join(f"{g}: {n}/{o}" for g, n, o in nfl_maturity.TOTAL_LEVELS) +
                     ". Each market uses the lower team grade. D is tracking only. "
                     "Data maturity is not confidence. QB samples cover the team, not a confirmed starter.")
    elif sport == "CBB":
        parts.append(
            f"**Spread | {CBB_SPREAD_VERSION}**: Joint opponent-adjusted ratings from "
            "prior current-season final margins, with ridge shrinkage, margins clipped "
            "to +/-35, neutral-aware home court, and capped rest effects. Requires "
            "five prior games and three opponents per team; sportsbook lines are not fitting inputs."
        )
    elif sport == "CFB":
        from cfb_challenger import VERSION, LEVELS
        parts.append(
            f"**Spread | {VERSION}**: Experimental opponent-adjusted FBS margins from prior "
            "current-season finals, including completed postseason rounds. Margins capped "
            "at 35 points; ridge shrinkage reduces the influence of sparse schedules. "
            "Home field adds 2.5 points except at neutral sites. Net sack rate and turnover "
            "margin adjustments are each capped at one point and require four usable games "
            "per team. Neither BCS1 nor sportsbook lines enter the projection."
        )
        parts.append("**Spread maturity (games / distinct opponents)**: " +
                     ", ".join(f"{g}: {n}/{o}" for g, n, o in LEVELS) +
                     ". Lower team grade applies. Below C or an even projection: no pick. "
                     "Maturity is not confidence. Roster changes are not modeled.")
    if sport in SETTINGS:
        minimum = SETTINGS[sport]["minimum_games"]
        opponents = "two" if sport == "NFL" else "three"
        version = nfl_maturity.TOTAL_VERSION if sport == "NFL" else TOTAL_VERSION
        parts.append(
            f"**Total | {version}**: Independent opponent-adjusted offense/defense "
            "scoring coefficients, fitted to same-season final scores before the game's "
            "Eastern calendar date. Ridge shrinkage anchors sparse schedules to seasonal "
            f"away/home scoring averages. Requires {minimum} games and {opponents} opponents "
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

"""
