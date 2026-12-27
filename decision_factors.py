"""Point-in-time evidence for projections. Pairs are away, home; margin effects favor home when positive."""
import json
import math


def unpack(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}


def encode(value):
    if not isinstance(value, dict):
        return None
    return json.dumps(value, allow_nan=False, separators=(",", ":"), default=float)


def section(pairs, points):
    return {"pairs": pairs, "points": points}


def rolling(states, ratings, league, venue, rest, config, rest_days):
    """Record inputs before the state advances to the next game."""
    basketball = hasattr(config, "pace_weight")
    recent_weight = config.recent_margin_weight if basketball else .25
    scoring_weight = .50 if basketball else .55
    margin_weight = .42 if basketball else .45
    pace_weight = config.pace_weight if basketball else 0
    matchup_weight = .78 - pace_weight if basketball else .72
    scored = [s.points_for_avg(league / 2) for s in states]
    allowed = [s.points_against_avg(league / 2) for s in states]
    margin = [s.margin_avg() for s in states]
    form = [s.recent_form() for s in states]
    pairs = {"Team rating": ratings, "Points scored": scored, "Points allowed": allowed,
             "Avg margin": margin, "Recent margin": form, "Prior games": [s.games for s in states],
             "Rest days": rest_days}
    points = {"Scoring": (scored[1] - scored[0]) * scoring_weight,
              "Defense": (allowed[0] - allowed[1]) * scoring_weight,
              "Avg margin": (margin[1] - margin[0]) * margin_weight,
              "Recent margin": (form[1] - form[0]) * recent_weight,
              "Venue": venue, "Rest": rest * config.rest_weight}
    total = total_section(scored, allowed, league, matchup_weight, .22 if basketball else .28)
    if basketball:
        totals = [s.total_avg(league) for s in states]
        total["pairs"]["Last 8 total"] = totals
        total["points"]["Recent totals"] = sum(totals) / 2 * pace_weight
    return {"Game": section(pairs, points), "Total": total}


def total_section(scored, allowed, league, matchup_weight, league_weight):
    bases = [(scored[i] + allowed[1-i]) / 2 for i in range(2)]
    return section({"Scoring input": scored, "Allowed input": allowed, "Before blend": bases},
                   {"Matchup": sum(bases) * matchup_weight, "League": league * league_weight})


def college_football(states, league, field, scale):
    ratings = [s.rating() for s in states]
    game = section({"Preseason rating": [s.preseason_rating for s in states],
                    "Prior weight": [s.prior_influence() for s in states],
                    "Current rating": [s.current_rating for s in states],
                    "Blended rating": ratings, "Prior games": [s.games for s in states]},
                   {"Rating gap": (ratings[1] - ratings[0]) / scale, "Venue": field})
    total = total_section([s.offense(league / 2) for s in states],
                          [s.defense(league / 2) for s in states], league, .78, .22)
    total["pairs"].update({"Preseason scored": [s.preseason_offense for s in states],
                           "Preseason allowed": [s.preseason_defense for s in states]})
    for key, attr in (("Last 6 scored", "points_for"), ("Last 6 allowed", "points_against")):
        samples = [getattr(s, attr)[-6:] for s in states]
        total["pairs"][key] = [sum(v) / len(v) if v else None for v in samples]
    return {"Game": game, "Total": total}


def numeric(x):
    return isinstance(x, (float, int)) and math.isfinite(x)


def challenger(sport, component, raw):
    data = unpack(raw)
    if not data:
        return {}
    sides = ("away", "home")
    profiles = [unpack(data.get(side)) for side in sides]

    def pair(key):
        return [data.get(side + "_" + key) for side in sides]

    def profile(key):
        return [team.get(key) for team in profiles]

    if component == "Total" and "projected_home_points" in data:
        # Each opponent-defense key refers to the OTHER team's defense.
        offense, defense = pair("offense"), pair("opponent_defense")[::-1]
        league = [data.get("league_away_points"), data.get("league_home_points")]
        points = {}
        if all(map(numeric, offense + defense + league)):
            points = {"League": sum(league), "Offense": sum(offense), "Defense": sum(defense)}
        return section({"Adjusted offense": offense, "Adjusted defense": defense, "League points": league,
                        "Team points": [data.get("projected_away_points"), data.get("projected_home_points")]},
                       points)
    if sport == "NFL" and component == "Game":
        pairs = {label: pair(key) for label, key in (("Net EPA", "net_epa"), ("QB EPA", "qb_epa"),
                 ("Early success gap", "early_success"), ("Explosive gap", "explosive"),
                 ("Sacks forced", "sacks_forced"), ("Sacks allowed", "sacks_allowed"))}
        return section(pairs, unpack(data.get("effects")))
    if sport == "CFB" and component == "Game":
        return section({"Team rating": profile("rating"), "Net sacks": profile("net_sack_rate"),
                        "Sacks forced": profile("sacks_forced"), "Sacks allowed": profile("sacks_allowed"),
                        "Turnover margin": profile("turnover_margin"), "Sack games": profile("sack_games"),
                        "Turnover games": profile("turnover_games")},
                       {"Rating gap": data.get("rating_gap"), "Venue": data.get("home_field"),
                        "Net sacks": data.get("sack_adjustment"), "Turnovers": data.get("turnover_adjustment")})
    if component == "Game" and "away_rating" in data:
        return section({"Team rating": pair("rating"), "Prior games": pair("games"), "Opponents": pair("opponents")},
                       {"Rating gap": data.get("rating_gap"), "Venue": data.get("home_court"),
                        "Rest": data.get("rest_adjustment")})
    if not all(profiles):
        return {}
    pairs = {"Adjusted offense": profile("offense"), "Adjusted defense": profile("defense"),
             "Pace": profile("pace"), "Prior games": profile("games"), "Opponents": profile("opponents")}
    for label, key in (("Effective FG", "efg"), ("Turnovers", "turnovers"), ("Off. rebounds", "rebounds"),
                       ("FT / FGA", "free_throws")):
        pairs[label] = profile(key)
        pairs["Opp. " + label] = profile("allowed_" + key)
    pairs["Before venue/rest"] = pair("points")
    return section(pairs, unpack(data.get(component.lower() + "_effects")))
