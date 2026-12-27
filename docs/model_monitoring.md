# Daily and Weekly Model Monitoring

## Access

Open **Reports** in the app sidebar from any sport. Select the report date
(Eastern), Daily or Weekly, and a sport. Download the combined results CSV or
the ZIP package. Archives come from the same configured history backend as
MLB; the deployed app and workflows must use the same Turso database.

GitHub Actions also keeps a backup under **Daily Model Monitoring > completed
run > Artifacts** for 90 days. The scheduled job runs at 14:00 UTC daily
(9 AM EST / 10 AM EDT). Run workflow manually for the first archive or an
updated same-day report. Weekly notes use fixed rules, not AI recommendations.
Attach the ZIP or combined CSV here for analysis.

## Contents

NFL, NBA, CBB, CFB and WNBA open **Perf > Model Performance** by default.
Model Results keeps the original signal grading. Model vs Market keeps the
sportsbook grading. Model Performance and its Model vs Challenger section use
locked projections, including numerical targets on games without a signal
or a quote. Use the summary and detail downloads to audit individual games.

New weekly packages include three review tables for each of the completed
week (period), rolling 30 days and season:

- `*_model_performance.csv`: hits, misses, hit percentage, winner accuracy,
  mean absolute error and signed bias. Game and NFL half projections hit
  when the projected team leads by at least the displayed margin. Totals
  hit when the combined score reaches the displayed total. Exact matches
  count as hits. Ties miss directional margins but are excluded from winner
  accuracy. Pending results, invalid scores and directionless margins are
  excluded. Margin projection and actual are signed home minus away;
  bias is projection minus actual. A lower target can be easier to hit.
- `*_model_vs_market.csv`: existing market summary restricted to book comparisons.
- `*_model_vs_challenger.csv`: projection metrics restricted to paired games,
  matching slate, release, scope, component and scores, per Challenger version.

Weekly `projection_detail.csv` and `matched_projection_detail.csv` provide
the underlying period records. Older archives retain their original contents.


- `combined.csv` and eight sport-specific CSVs: the selected period's records.
- Period, rolling-30-day, and season summaries and selected-team records.
- Period matched market detail plus period, rolling-30 and season matched
  summaries for both spread and total components.
- Collection health: stored games with quotes, unverified histories, stale
  timestamps, duplicate identities, overdue pending results, and latest
  recorded workflow outcome/link.
- Weekly `review.md` contains NFL, NBA, CBB, CFB and WNBA reviews, followed by
  a consolidated executive summary. The package also includes separate
  `review_<sport>.md` files and `executive_summary.md`. In Reports > Weekly
  choose All for the sequence or one sport for its review. Written reviews
  use the completed week across all game scopes; filters apply to the tables.
  Executive highlights use the largest game, baseline market and matched
  cohorts within each sport. Team records measure margin attainment, not
  outright wins. Recommendations flag follow-up checks, never change models.

Stored factor notes and available snapshot context are exported separately;
context such as weather is not necessarily a prediction input.
Archive payloads are compressed in storage; the index loads only metadata,
and the app fetches only the selected date's two packages.

Daily means the prior ET slate plus older settlements first observed on the
report date. First initialization of each sport's settlement ledger does not
relabel its historical finals as new. Repeated generation replaces that day's
archive, not picks or forecasts. Corrections replace records in summaries.
Weekly means the last completed Monday-Sunday week. Period summaries may
include newly observed older settlements; rolling and season summaries always
use slate dates. Season cohorts are kept separate; the season summary selects
the latest known season independently for each sport. MLB uses calendar year.
Unknown seasons stay in period/rolling reports but not season summaries.

Winner/model grading, internal scoring environment, projection-only accuracy,
and sportsbook grading remain separate. Model versions and market releases
are not pooled. Win percentages exclude pushes, pending and no-signal rows.
MAE and signed bias use final scores and frozen projections. Positive bias
means the projection exceeded the actual margin/total. Hypothetical returns
use one unit risked and only valid captured odds; these are not actual wagers.
Multiple books are separate price comparisons, not independent games.

Team records refer to the team selected, not both participants. Totals do not
have a picked team. Matching requires the same event, slate, baseline/release,
component, normalized book, home spread/total, captured timestamp, and rule,
settled on both tracks. Ambiguous duplicate identities are excluded and flagged.
No odds or predictions are reconstructed retrospectively.

## Collection Audit

| Sport | Automatic snapshots | Settlement path |
|---|---|---|
| MLB | Hourly | Existing 30-day reconciliation after snapshot |
| NFL | Hourly at :15 | Existing nearby-week revisits and market reconciliation |
| NBA | Enabled hourly at :45 | New default three-day revisit, existing immutable-prediction writer and market reconciliation |
| CBB | Hourly at :30 | Existing pending model/market reconciliation |
| CFB | Hourly | Existing pending history and market reconciliation |
| WNBA | Hourly | Existing recent-slate revisit and market reconciliation |
| NHL | Manual, unchanged | Explicit slate snapshot revisit required |
| MLS | Manual, unchanged | Existing recent-slate revisit on manual invocation |

Every snapshot workflow now attempts to record its outcome even after failure.
Telemetry starts after deployment; earlier job history is not inferred. A job
that cannot install/import dependencies or reach storage may also fail to
record telemetry. Missing/stale telemetry is a warning, not proof of success.
No-game days and offseasons can legitimately have old snapshot timestamps.
The health report does not assert complete slate coverage without a separately
verified schedule inventory. NBA rows older than its revisit window and any
other unresolved results remain visible as overdue; they are not guessed.
The first report appears after the new workflow successfully executes.

## Review Cadence

NFL and CFB Team Discipline uses prior completed games in saved pregame
analysis (nflverse team stats and ESPN team box scores). These are not
prediction inputs or actual penalties from the game being evaluated.
Weekly `football_penalties.csv` includes season and last-five averages.
Net is team minus prior opponents, using games with both sides available.
Per 100 plays uses total team penalties divided by combined offensive and
defensive scrimmage plays times 100. Missing data is not zero.
Weekly margin records compare each projected team's pregame penalty yards
per game with its upcoming opponent's average. Games missing either
average are excluded from that comparison; locked history is not backfilled.


Daily: inspect collection health, settlement changes, projection errors and
notable disagreements. Weekly on Monday: review the completed week against
rolling 30 days and season results. Monthly: consider promotion only with
adequate forward evidence. No automatic weight changes or promotions.

Use this recommendation log in each review:

| Review Date | Sport / Version | Evidence / Sample | Recommendation | Disposition | Follow-up Date | Outcome |
|---|---|---|---|---|---|---|
| | | | | Monitor / Investigate / Test / Propose Promotion | | |

Small samples are inconclusive. Revisit earlier recommendations before adding
new ones. Changes require approval, a new model version, and forward testing;
keep historical forecasts unchanged.

## Local Commands

`python generate_monitoring_reports.py --output monitoring-artifacts`

This reads all configured sport histories and writes only monitoring tables
and report files. It does not collect current quotes, grade source tables, or
modify models. Snapshot workflows perform collection and source settlement.
Local SQLite and production Turso histories are separate unless explicitly
configured otherwise. Do not treat local empty reports as production evidence.
