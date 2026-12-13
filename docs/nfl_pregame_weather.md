# NFL Pregame Weather

Weather is informational only. Neither the baseline nor challenger receives
weather-derived features or automatic point adjustments in this release.

## Collection

The NFL snapshot job resolves the game's actual `stadium_id` from its nflverse
schedule against the [Stadiums coordinate directory](https://github.com/greerreNFL/Stadiums).
It does not assume a home team's usual stadium or guess coordinates from a city.
Unknown IDs, including any new stadium absent from the directory, are explicitly
unavailable. Coordinate source and stadium ID are stored with each capture.

U.S. outdoor forecasts use the [National Weather Service API](https://www.weather.gov/documentation/services-web-api):
`/points/{latitude},{longitude}` resolves hourly and gridded forecast URLs.
The selected hourly period must contain the scheduled kickoff. Temperature,
precipitation probability, conditions, and wind description come from that
hour; numeric wind and gusts come from matching grid intervals. Wind units are
converted to mph. Missing data remain unavailable, never assumed zero. Hourly
and grid issuance times are checked for future dates and 24-hour staleness.

The source provides a roughly seven-day horizon. Games beyond it, unavailable
kickoff hours, international venues, missing coordinates, and provider failures
are explicit coverage gaps. No paid provider or API key is required. Up to four
games are collected concurrently; each request has a 15-second timeout.

Roof classification uses nflverse schedule metadata, not the coordinate
directory's potentially historical roof labels. Fixed domes are Indoor and
do not request outside weather. `open`, `closed`, and `retractable` metadata
are conservatively labeled retractable with position unverified; they are not
treated as live confirmation of roof position. Outdoor weather is still shown
for these sites with that qualification. Unknown exposure remains Unknown.

## Storage and Locking

The current pregame context is saved as `weather_context` on `nfl_model_history`.
Successful captures append to `nfl_weather_observations`, keyed by game and
model/market releases and capture time. Captures include kickoff, venue,
provider URLs, issuance times, forecast hour, and collection time.

Eligible pregame captures refresh hourly with the existing snapshot workflow.
Failed refreshes preserve the previous successful forecast. This means the last
available capture is not necessarily a fresh forecast; the card displays its
capture and issuance timestamps. At kickoff the stored forecast is frozen.
Locked games cannot reopen or acquire retrospective weather, and games first
seen after kickoff receive no pregame weather context.

Existing stored weather is not relabeled when a schedule changes; the card
shows the forecast's scheduled time and flags mismatched kickoff times.
Forecast acquisition failure never changes the model pick or cancels collection
of other data. The UI reads stored JSON only and performs no weather requests.

## Validation

Tests cover hour matching, unit conversion, partial provider failures, stale
issuance, indoor/retractable/international handling, future and post-start
rejection, pregame refresh and locking, append-only observations, prediction
parity, and rendering without network requests. A live NWS smoke check at
Paycor Stadium successfully returned temperature, wind, gusts, and precipitation
probability. This did not write production history or change any prediction.
