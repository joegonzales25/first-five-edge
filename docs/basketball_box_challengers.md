# Basketball box-score Challengers

NBA, CBB and WNBA snapshot jobs opt in on the current Eastern slate.
No page-load box requests, historical forecasts, betting advice, or automatic promotions.
PG1, MAD1 and WNBA1 projection formulas are unchanged.

- Each nonempty current slate attempts at most 40 missing prior same-season
  ESPN game summaries, newest first, with four workers. Monitor the "boxes"
  and "advanced forecasts" lines in the snapshot logs. Unavailable summaries
  retry after 24 hours. Changed final scores invalidate cached boxes; same-score
  stat revisions are not detected. The cache holds one compact row per event.
- Each team's grade uses valid prior same-season boxes and distinct opponents.
  A requires 20 games / 10 opponents, B 12 / 6, C 6 / 3, D 3 / 2.
  Both thresholds must be met. The weaker grade applies to the matchup.
  D is experimental tracking only; below D no box forecast is issued.
  This measures data maturity, not confidence. Frozen grades appear on cards
  and in monitoring summaries. Matched rows share the Challenger grade for
  like-for-like comparisons. Legacy records remain ungraded.
  Partial season coverage is possible, especially while warming up. Existing
  score-only totals and CBB spread remain fallbacks. No NBA/WNBA spread is
  invented when the box data is insufficient.
- Estimated possessions average both teams' FGA + 0.44 FTA - offensive
  rebounds + total turnovers. Normalize pace to regulation minutes. Fit joint
  offense/defense ratings per 100 possessions with sport-specific ridge
  shrinkage. Match shooting, turnover, offensive rebound and free throw
  rates against opponent rates allowed. Home court and rest affect margin
  only. No travel distances, injuries, prices or baseline projections.
- Experimental versions: 0.3.0-box-spread-test and 0.3.0-box-total-test.
  The NBA/WNBA side is frozen with the total calculation; CBB retains its
  existing separate spread storage. Market tracks have distinct version keys.
  A first saved fallback stays frozen even if more boxes arrive before tip.
  Evaluate via Reports by version; quoted comparisons and outright winner
  records are separate. No historical backtest.

## Optional usage monitoring

Configure GitHub Actions secrets TURSO_ORG_SLUG and TURSO_PLATFORM_TOKEN
for the monitoring step only. Use a platform credential authorized for
organization usage, not the database auth token. Do not put it in the app.
Weekly reports include turso_usage.csv with organization billing-cycle
usage at generation time, not the prior week's consumption. Free-plan
reference limits are 500M reads, 10M writes and 5 GB storage. Status bands
start at 70%, 85% and 95%. Missing credentials or API failures do not block
model reports. See https://docs.turso.tech/api-reference/organizations/usage .
