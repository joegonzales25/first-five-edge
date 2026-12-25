# Challenger Totals: 0.1.0-totals-test

Experimental independent full-game totals for NFL, NBA, CBB, CFB, and WNBA.
Existing baseline models and challenger spread versions are unchanged.

## Model

Only historical final scores are inputs. Each sport is fitted separately with
offensive scoring coefficients and opposing defensive coefficients, centered on
that season's away/home scoring averages. Ridge regularization shrinks sparse
or disconnected schedules toward those averages. The predicted game total is
the sum of both teams' expected points. Market prices, baseline projections,
and existing challenger diagnostic totals are not training inputs.

This first version does **not** claim possession adjustment, play-by-play
efficiency, injuries, lineup availability, weather, or a calibrated betting
probability. No confidence grade is assigned.

Training uses valid, deduplicated completed games from the same season, strictly
before the target game's Eastern calendar date. Same-day, target-game, future,
unfinished, non-finite, fractional, and negative-score observations are excluded.
NFL date-only schedule fields are interpreted as calendar dates, not shifted
back a day by UTC conversion. Dates and season identifiers must be available.

| Sport | Minimum Games Per Team | Minimum Opponents | Ridge |
|---|---:|---:|---:|
| NFL | 4 | 3 | 6 |
| CFB | 4 | 3 | 8 |
| NBA | 6 | 3 | 12 |
| CBB | 6 | 3 | 10 |
| WNBA | 6 | 3 | 8 |

These are initial experimental settings, not optimized or validated thresholds.
Insufficient history leaves the projection unavailable rather than copying the
baseline or the sportsbook total.

## Forward Tracking

The existing scheduled sport snapshot scripts compute the new component.
`challenger_total_predictions` lives alongside existing tables in each sport's
configured SQLite/Turso history backend. The first eligible pregame projection,
calculation inputs, timestamp, and totals version are immutable. No prediction
is inserted retrospectively when a game is live or final.

Valid pregame quotes are paired with that frozen forecast in the existing
market-forward tables under track `Challenger`, component `total`, version
`0.1.0-totals-test`. Spread challenger records retain their original versions.
Missing quotes are not invented: a stored projection remains visible, but no
Over/Under comparison or colored market result appears until a real pregame
quote was captured. WNBA now requests pregame ESPN market observations using
the same guarded collector; provider availability is not guaranteed.

Over means the projection exceeds the captured total; Under means it is below.
An exact match produces No Difference. Final actual totals grade Cover/Miss/Push
through the existing forward-report rules and Win/Loss/Push on the game card.
Finals update results only; they cannot replace forecasts or reopen locked quotes.

Unpriced ESPN-ID forecasts can settle from the same verified-final-score reader;
this never requests historical prices. NFL composite schedule IDs settle when
their scheduled snapshot workflow revisits the game. Missing final data remains
pending rather than being guessed. All settlement requests run in scheduled
snapshot jobs, not on game-card page loads.

## Reports And Evaluation

The Challenger Total cell and Model & Market analysis read stored forecasts.
Reports include challenger total market comparisons and their separate version.
Challenger Totals Evaluation reports absolute score error and projection bias
for genuinely saved, settled forecasts, including those without priced quotes.
Positive bias means the forecast was higher than the actual total.

Monitor chronological out-of-sample MAE, signed bias, Over/Under records,
projection-difference groups, sample size, and availability before changing the
model. A favorable small-sample record is not evidence of a calibrated edge.
New versions should start new forward cohorts, not overwrite old predictions.
