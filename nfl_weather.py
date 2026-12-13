"""Informational pregame forecasts. Never changes model features or predictions."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from io import StringIO
import json
import math
from urllib.parse import urlparse

import pandas as pd
import requests

STADIUMS_URL = "https://raw.githubusercontent.com/greerreNFL/Stadiums/main/data/stadiums.csv"
HEADERS = {"User-Agent": "FirstFiveEdge (https://github.com/joegonzales25/first-five-edge)",
           "Accept": "application/geo+json"}


def finite(value):
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError):
        return None


def load_stadium_locations():
    response = requests.get(STADIUMS_URL, timeout=15)
    response.raise_for_status()
    frame = pd.read_csv(StringIO(response.text), dtype={"stadium_id": str})
    if not {"stadium_id", "stadium_name", "lat", "lon", "country"}.issubset(frame.columns):
        raise ValueError("Stadium location directory is incomplete")
    if frame["stadium_id"].duplicated().any():
        raise ValueError("Ambiguous stadium IDs")
    return {row["stadium_id"]: row.to_dict() for _, row in frame.iterrows()}


def nws_json(url):
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.netloc != "api.weather.gov":
        raise ValueError("Unexpected weather endpoint")
    response = requests.get(url, headers=HEADERS, timeout=15)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or not isinstance(payload.get("properties"), dict):
        raise ValueError("Invalid NWS response")
    return payload


def grid_value(grid, field, kickoff):
    series = (grid.get("properties") or {}).get(field) or {}
    for item in series.get("values") or []:
        try:
            start, duration = item["validTime"].split("/")
            start = pd.to_datetime(start, utc=True)
            if start <= kickoff < start + pd.Timedelta(duration):
                return finite(item.get("value")), series.get("uom")
        except (KeyError, TypeError, ValueError):
            continue
    return None, None


def wind_mph(grid, field, kickoff):
    value, unit = grid_value(grid, field, kickoff)
    factors = {"wmoUnit:km_h-1": 0.621371, "wmoUnit:m_s-1": 2.236936,
               "wmoUnit:mi_h-1": 1.0}
    return round(value * factors[unit], 1) if value is not None and value >= 0 and unit in factors else None


def collect_weather(row, game, stadiums, now=None):
    captured = pd.to_datetime(now or datetime.now(timezone.utc), utc=True)
    kickoff = pd.to_datetime(row.get("Scheduled Kickoff"), utc=True, errors="coerce")
    if pd.isna(kickoff) or captured >= kickoff or str(row.get("Status")).lower() not in {"scheduled", "pre-game", "preview"}:
        return None
    stadium_id = str(game.get("stadium_id") or "")
    venue = stadiums.get(stadium_id, {})
    roof = str(game.get("roof") or "").lower()
    exposure = ("Indoor" if roof in {"dome", "indoors", "indoor"} else
                "Retractable - position unverified" if roof in {"retractable", "open", "closed"} else
                "Outdoor" if roof == "outdoors" else "Unknown")
    result = {"version": 1, "status": "Unavailable", "captured_at": captured.isoformat(),
              "scheduled_kickoff": kickoff.isoformat(), "stadium_id": stadium_id,
              "stadium": game.get("stadium") if isinstance(game.get("stadium"), str) else None,
              "exposure": exposure, "roof_source": "nflverse schedule",
              "roof_position": "Unverified" if exposure.startswith("Retractable") else "Not applicable",
              "location_source": STADIUMS_URL, "source": "National Weather Service",
              "temperature_f": None, "wind_mph": None, "wind_gust_mph": None,
              "precipitation_probability": None}
    if not venue:
        result["reason"] = "Stadium coordinates unavailable"
        return result
    result["stadium"] = venue["stadium_name"] if isinstance(venue.get("stadium_name"), str) else result["stadium"]
    if venue.get("country") not in {"United States", "USA", "US"}:
        result["reason"] = "International venue - NWS coverage unavailable"
        return result
    if exposure == "Indoor":
        result.update(status="Indoor", reason="Outdoor forecast not applicable to playing conditions")
        return result
    latitude, longitude = finite(venue.get("lat")), finite(venue.get("lon"))
    if latitude is None or longitude is None or not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        result["reason"] = "Stadium coordinates unavailable"
        return result
    result.update(latitude=latitude, longitude=longitude)
    if kickoff - captured > pd.Timedelta(days=7):
        result["reason"] = "Kickoff outside seven-day forecast horizon"
        return result
    try:
        point = nws_json(f"https://api.weather.gov/points/{latitude:.4f},{longitude:.4f}")["properties"]
        hourly_url = point["forecastHourly"]
        hourly = nws_json(hourly_url)["properties"]
        updated = pd.to_datetime(hourly.get("updateTime") or hourly.get("generatedAt"), utc=True, errors="coerce")
        if pd.isna(updated) or updated > captured or captured - updated > pd.Timedelta(hours=24):
            raise ValueError("Forecast issuance time missing or stale")
        period = next((p for p in hourly.get("periods", [])
                       if pd.to_datetime(p["startTime"], utc=True) <= kickoff < pd.to_datetime(p["endTime"], utc=True)), None)
        if not period:
            result["reason"] = "Kickoff hour not available in forecast"
            return result
        grid = {}
        grid_updated = None
        try:
            grid = nws_json(point["forecastGridData"])
            grid_updated = pd.to_datetime((grid.get("properties") or {}).get("updateTime"), utc=True, errors="coerce")
            if pd.isna(grid_updated) or grid_updated > captured or captured - grid_updated > pd.Timedelta(hours=24):
                grid = {}
                grid_updated = None
        except (requests.RequestException, KeyError, ValueError, TypeError):
            pass
        temperature = finite(period.get("temperature"))
        unit = period.get("temperatureUnit")
        temperature = temperature if unit == "F" else temperature * 1.8 + 32 if unit == "C" and temperature is not None else None
        probability = finite((period.get("probabilityOfPrecipitation") or {}).get("value"))
        captured = pd.to_datetime(now or datetime.now(timezone.utc), utc=True)
        if captured >= kickoff:
            return None
        result.update(status="Forecast", captured_at=captured.isoformat(), forecast_updated_at=updated.isoformat(),
                      forecast_start=period["startTime"], forecast_end=period["endTime"], source_url=hourly_url,
                      grid_source_url=point.get("forecastGridData") if grid else None,
                      grid_forecast_updated_at=grid_updated.isoformat() if grid_updated is not None else None,
                      temperature_f=round(temperature, 1) if temperature is not None else None,
                      wind_mph=wind_mph(grid, "windSpeed", kickoff), wind_gust_mph=wind_mph(grid, "windGust", kickoff),
                      wind_description=period.get("windSpeed"), wind_direction=period.get("windDirection"),
                      precipitation_probability=probability if probability is not None and 0 <= probability <= 100 else None,
                      conditions=period.get("shortForecast"))
    except (requests.RequestException, KeyError, ValueError, TypeError):
        result["reason"] = "Weather provider unavailable or forecast invalid"
    return result


def attach_nfl_weather(slate, games, now=None):
    result = slate.copy()
    result["Weather Context"] = None
    if result.empty:
        return result
    cutoff = pd.to_datetime(now or datetime.now(timezone.utc), utc=True)
    eligible = result["Status"].astype(str).str.lower().isin(["scheduled", "pre-game", "preview"])
    eligible &= pd.to_datetime(result["Scheduled Kickoff"], utc=True, errors="coerce", format="mixed").gt(cutoff)
    if not eligible.any():
        return result
    try:
        stadiums = load_stadium_locations()
    except (requests.RequestException, ValueError, TypeError):
        stadiums = {}
    by_id = {str(row["game_id"]): row.to_dict() for _, row in games.iterrows()}
    def fetch(item):
        index, row = item
        try:
            context = collect_weather(row, by_id.get(str(row["Game ID"]), {}), stadiums, now)
            return index, json.dumps(context, allow_nan=False) if context else None
        except (ValueError, TypeError):
            print(f"NFL weather unavailable for {row['Game ID']}: invalid source data.")
            return index, None
    with ThreadPoolExecutor(max_workers=4) as pool:
        for index, raw in pool.map(fetch, result.loc[eligible].iterrows()):
            result.at[index, "Weather Context"] = raw
    available = sum(decode_weather(raw).get("status") in {"Forecast", "Indoor"} for raw in result["Weather Context"])
    print(f"NFL pregame weather coverage: {available}/{len(result)} games; informational only.")
    return result


def decode_weather(raw):
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
        return value if isinstance(value, dict) else {}
    except (ValueError, TypeError):
        return {}


def valid_weather_context(raw, kickoff, now):
    value = decode_weather(raw)
    cutoff = pd.to_datetime(kickoff, utc=True, errors="coerce")
    captured = pd.to_datetime(value.get("captured_at"), utc=True, errors="coerce")
    scheduled = pd.to_datetime(value.get("scheduled_kickoff"), utc=True, errors="coerce")
    now = pd.to_datetime(now, utc=True, errors="coerce")
    if value.get("version") != 1 or any(pd.isna(t) for t in [cutoff, captured, scheduled, now]):
        return None
    if scheduled != cutoff or not captured <= now < cutoff:
        return None
    if value.get("status") not in {"Forecast", "Indoor", "Unavailable"}:
        return None
    if value.get("status") == "Forecast":
        start = pd.to_datetime(value.get("forecast_start"), utc=True, errors="coerce")
        end = pd.to_datetime(value.get("forecast_end"), utc=True, errors="coerce")
        issued = pd.to_datetime(value.get("forecast_updated_at"), utc=True, errors="coerce")
        if any(pd.isna(t) for t in [start, end, issued]) or not start <= cutoff < end or issued > captured:
            return None
    try:
        return json.dumps(value, allow_nan=False)
    except (ValueError, TypeError):
        return None
