# CBB Spread Challenger

Version: `0.1.0-adjusted-test`. Experimental, informational forward test only.
The existing `0.1.0-test` baseline and its totals are unchanged.

## Calculation

Fit team ratings jointly using completed current-season games strictly before the
slate's Eastern calendar date. All games on a slate share that cutoff. Ratings
minimize squared errors for home rating minus away rating, with ridge penalty 8
per team. This adjusts for the opponents actually played and pulls sparse
schedules toward average, rather than adding the same margin through several
features. No sportsbook line is used to fit ratings.

Historical winning margins are clipped to +/-35 before subtracting venue and
rest effects. Home court is 2.8 points, zero at neutral sites. Rest differential
is capped at +/-3 days and multiplied by 0.18. Forecast home margin is the
rating difference plus those venue and rest effects. These starting constants
are conservative experimental choices, not optimized or calibrated claims.

At least five prior games and three distinct opponents per team are required
for a tracked projection. Winner confidence retains the baseline's thresholds:
C at 5.5 points / five games, B at 7.5 / eight, A at 10 / twelve; neutral sites
cap A to B. These are winner labels, not probabilities of covering a spread.
Tracked forecasts below the winner threshold still enter the market comparison,
as do baseline forecasts; neither track is silently filtered by recent results.
No challenger totals, injury adjustment, possession model, or calibrated cover
probabilities are claimed. Results against low-division opponents remain a
limitation until verified classification is available.

## Storage and comparison

The first eligible pregame challenger forecast, calculation JSON, version, and
timestamp are added to the existing CBB history row and never recalculated in
storage. Existing baseline forecasts are not changed. Adding a challenger to an
older baseline row is allowed only while the game is still pregame and kickoff
is in the future. No historical challenger forecasts are backfilled.

The calculation JSON stores the training cutoff/count, ratings, team game and
opponent counts, and all venue/rest/regularization inputs needed to explain the
margin. A later forecast cannot replace it. Market observations pair each frozen
forecast with the same currently captured quote; no post-start prices are added.
Matched-spread reporting requires identical book, line, quote time, and rule.
Use that matched set to compare forward performance rather than unpaired totals.

## Result reconciliation

Each snapshot run first settles stored market comparisons. CBB model history
then reuses those final scores, or requests ESPN summaries by event ID for
unresolved games. Only verified completed scores are imported. Existing final
model rows are regraded against their original frozen pick and scoring baseline
to repair legacy inconsistencies. Forecasts, quotes, creation times, and existing
lock/grade timestamps are preserved. Unresolved older games are counted in logs.
The same process runs when the daily slate is empty.

## Next evaluation

Keep the baseline and challenger side by side for the remainder of the season.
Monitor the existing projection-difference bands (under 2, 2-5, 5-10, 10+) and
matched spread records. Do not promote the retrospectively strongest band or
change winner labels into betting recommendations on this sample alone.
