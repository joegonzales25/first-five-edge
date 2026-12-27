"""Display-only basketball snapshot fields, separate from prediction inputs."""
import json

import pandas as pd


def encode_card_context(row):
    context = {}
    if isinstance(row.get("Decision Factors"), dict):
        context["Decision Factors"] = row["Decision Factors"]
    for key in ("Away Record", "Home Record", "Away Abbreviation", "Home Abbreviation", "Away Last 5 Results", "Home Last 5 Results",
                "Key Factors List", "Sort Date", "Away Conference", "Home Conference", "Away Rank", "Home Rank"):
        value = row.get(key)
        if isinstance(value, list) or pd.notna(value):
            context[key] = int(value) if key.endswith(" Rank") else value
    return json.dumps(context, default=str, allow_nan=False)


def basketball_cards(sport, history, markets):
    by_game = {}
    for market in markets:
        by_game.setdefault(str(market["game_id"]), []).append(market)
    cards = []
    for saved in history:
        context = json.loads(saved.get("card_context") or "{}")
        quotes = by_game.get(str(saved["game_id"]), [])
        kickoff = context.get("Sort Date") or next(
            (r["scheduled_kickoff"] for r in quotes if r.get("scheduled_kickoff")), None)
        card = {key.replace("_", " ").title(): value for key, value in saved.items()}
        card.update({
            "Sport": sport, "Game ID": saved["game_id"], "Away": saved["away_team"], "Home": saved["home_team"],
            "Sort Date": kickoff, "Stored Markets": quotes, "Early Edge": "Model Pending" if sport == "WNBA" else "First Half Pending",
            "Winner Result": saved.get("side_result") or "Pending",
            "Side Result": saved.get("side_result") or "Pending",
            "Scoring Result": saved.get("scoring_result") or "Pending",
            "Away Abbreviation": context.get("Away Abbreviation"),
            "Away Record": context.get("Away Record"),
            "Decision Factors": context.get("Decision Factors"),
            "Home Record": context.get("Home Record"),
            "Home Abbreviation": context.get("Home Abbreviation"),
            "Away Last 5 Results": context.get("Away Last 5 Results") or [],
            "Home Last 5 Results": context.get("Home Last 5 Results") or [],
            "Key Factors List": context.get("Key Factors List") or ["Key factors unavailable for this snapshot"],
        })
        if sport == "CBB":
            card["Stored Challenger"] = saved
            for key in ("Away Conference", "Home Conference", "Away Rank", "Home Rank"):
                card[key] = context.get(key)
        cards.append(card)
    return pd.DataFrame(cards)
