# College Football Edge Detector v0 Plan

## Status

```text
Experimental v0 implemented; shadow validation pending
Market release: 0.1.0-test
Model baseline: 0.3.0-test
Scheduled snapshots: hourly with 14-day reconciliation
```

The policy interview and experimental v0 build are complete. No CFB model
outputs are production decisions until the data-source review, backtest,
shadow validation, grading audit, and release approval are complete.

## Product Scope

College Football is a separate Edge Detector market. It should reuse the shared
product shell, snapshot discipline, lock rules, performance-report shape, and
Official / Lean / Watch vocabulary while keeping all model logic, thresholds,
history, and performance isolated from NFL and other sports.

Model output is informational only. The agent should not provide staking
guidance, bankroll language, or implied guarantees.

## V0 Shape

The following approved shape is implemented for experimental testing:

```text
Competition pool: FBS-focused
Primary market: Full Game side / moneyline-style team edge
Secondary market: Scoring environment
Planned market: First Half side
Discovery tiers: Lean and Watch
Selection posture: Very selective
Data cost: Free/public sources first
Storage: Separate CFB Turso history
Snapshots: Separate hourly CFB workflow with a 14-day pending-result reconciliation
Performance: Official, Lean, and Watch reported separately
```

Spread and total recommendations should not be presented unless reliable
market lines and line timestamps are explicitly added to the data contract.
Without those fields, v0 should describe team-side and scoring-environment
edges rather than claiming against-the-spread or over/under value.

## Shared Output Contract

Each tracked CFB decision should preserve:

```text
model_version
market_version
slate_date
market
game
pick
confidence
score
signal_type
tracking_segment
result
stored_outcome
status
created_at
updated_at
locked_at
snapshot_status
outcome
```

Official Picks, Leans, and Watches must be frozen from stored pregame snapshots
and graded separately. Page loads must never create or rewrite prediction
history.

## Provisional Model Pillars

Candidate factors for later approval:

```text
Team strength and opponent adjustment
Offensive and defensive efficiency
Explosiveness and finishing drives
Success rate and early-down efficiency
Havoc, turnovers, and sack pressure
Special teams
Quarterback and roster availability
Home field, neutral site, travel, rest, and altitude
Recent form with season-long priors
Conference and schedule strength
Weather
Market context, only if reliable timestamped lines are approved
```

Small samples, roster turnover, coaching changes, uneven schedules, FBS/FCS
matchups, and bowl opt-outs require explicit uncertainty downgrades.

## Snapshot And Performance Contract

CFB should follow the shared release-lockdown rules:

```text
Pregame decisions may update until kickoff.
The latest stored pregame snapshot locks at kickoff.
Locked picks and segments cannot change.
Post-kickoff runs may update status and results only.
Missing pregame snapshots are Not Tracked.
Performance cards, detail rows, and exports must reconcile.
Current-slate freshness comes from stored CFB snapshot history.
Performance pages default to the latest tracked slate and use report filters.
```

## Interview Decision Log

### 1. Competition Pool

Status: Approved for v0; scope adjustment deferred

Approved starting rule:

```text
Model FBS teams.
Include regular-season FBS-vs-FBS games.
Allow FBS-vs-FCS games on the slate, but cap them at Watch unless a later
backtest supports stronger treatment.
Exclude FCS-vs-FCS games from v0.
```

Rationale: FBS provides broader public data coverage and more comparable team
quality. FCS depth, roster, injury, and efficiency data are less consistent.

Revisit after data-source validation and backtesting. That review may support
expansion beyond this pool or a narrower scope such as ranked teams, selected
conferences, or games that meet minimum data-completeness requirements.

### 2. Official Market Scope

Status: Approved for v0

```text
Full Game side / team edge: Official-eligible
Scoring environment: Lean or Watch only
First Half side: Lean or Watch until halftime data is validated
Spread and totals: Excluded until reliable timestamped market lines are added
```

Full Game side is the only initial Official-eligible market. Scoring and First
Half outputs must remain separate discovery decisions and must not affect the
official Full Game performance record.

The approved scope does not imply against-the-spread or over/under value.
Those markets require stored market lines and line timestamps before they can
be modeled, locked, or graded.

### 3. Schedule Scope

Status: Approved for v0

```text
Regular season: Included
Conference championships: Included
College Football Playoff: Included
Non-playoff bowls: Included from December 22, 2026 (see cfb_bowl_coverage.md)
Preseason and spring games: Excluded
```

CFP decisions must be downgraded when quarterback, roster, coaching, or other
material availability information is incomplete. Non-playoff bowls were excluded
initially because opt-outs, transfers, coaching changes, and motivation create
a materially different prediction environment. The approved December 22, 2026
scope expansion adds bowl coverage with availability warnings and separate
report filters; it does not add numerical availability adjustments.

### 4. First Half Activation Gate

Status: Approved for v0

First Half remains graded Lean/Watch discovery until all requirements are met:

```text
Reliable current and historical halftime scores
At least two complete backtest seasons
Separate First Half thresholds and confidence calibration
Stored pregame First Half snapshots
Independent First Half grading and performance cards
Promotion supported by First Half results, not Full Game performance
```

Moving First Half to Official eligibility requires a reviewed market-release
change. It must not be promoted automatically when the data source begins
returning halftime scores.

### 5. Scoring Environment Grading

Status: Approved for v0

```text
Outputs: High, Low, or Neutral Scoring Environment
High/Low segment: Lean or Watch discovery
Neutral segment: No Edge and not graded
Grading reference: Stored pregame model scoring baseline
Sportsbook total: Not used in v0
```

High and Low describe model-relative scoring environments. They must not use
Over/Under terminology or imply value against a market total. Promotion to
Official eligibility requires separate scoring-model validation, calibration,
and an approved market-release change.

### 6. Neutral Sites And Rivalries

Status: Approved for v0

```text
Neutral site: Remove standard home-field advantage
Venue: Verify the actual venue instead of trusting listed home designation
Rivalry: Never creates an edge by itself
Rivalry uncertainty: May downgrade confidence one tier
Conference championship / CFP: Apply neutral-site handling when applicable
```

A rivalry downgrade is not mandatory when backtesting supports stable matchup
behavior and current inputs are complete. The reason for applying or waiving a
downgrade should be preserved in the card analysis and snapshot details.

### 7. Availability Downgrades

Status: Approved for v0

```text
Starting quarterback confirmed out: Recalculate and cap at Lean
Starting quarterback uncertain: Cap at Watch
Multiple material unit absences: Downgrade one tier
Midseason head-coach or coordinator change: Cap at Lean
Incomplete availability data: Cap at Watch
Confirmed normal availability: No downgrade
```

Pregame snapshots may update the pick, segment, and confidence when material
availability changes. Once kickoff locks the snapshot, later runs may update
results only. An earlier Official pick must not be preserved before kickoff
after a material availability change invalidates its eligibility.

### 8. Weather Policy

Status: Approved for v0

```text
Primary weather input: Sustained wind and gusts
Rain or snow alone: Does not create an edge
Precipitation: Use with wind, temperature, field, and team-style context
Extreme temperature or altitude: Situational adjustment
Severe weather / relocation / uncertain kickoff: Cap at Watch
Weather provenance: Store forecast or observation timestamp
```

Weather may adjust a side decision and the discovery scoring environment, but
it must not independently create an Official side pick. Weather inputs should
be refreshed before kickoff and frozen with the locked snapshot.

### 9. Data Source

Status: Approved for v0

```text
Primary source: ESPN public college-football scoreboard and team endpoints
Persistent storage: Separate CFB tables in Turso
Optional enrichment: CollegeFootballData REST API v2 when a key is available
Secrets: GitHub Actions and Streamlit secrets for storage; CFBD is optional
Paid upgrade: Only when measured call volume or required endpoints justify it
```

ESPN provides the v0 schedule, FBS membership, status, scores, first-half
line scores, venue, and neutral-site fields without an API key. CFBD may enrich
missing classifications, conference labels, venues, notes, or historical
line scores when a key is configured, but a missing or failed CFBD key must not
prevent a snapshot. The loader records source provenance on every row.

Current references:

- [CFBD API tiers](https://collegefootballdata.com/api-tiers)
- [CFBD REST API schema](https://api.collegefootballdata.com/)

The Streamlit page must read stored CFB snapshots from Turso. It must not call
CFBD to create or mutate prediction history during page loads.

### 10. Historical Backtest Window

Status: Approved for v0

```text
Core seasons: 2018-2025
Included games: FBS regular season, conference championships, and CFP
2020 season: Diagnostic-only; exclude from primary calibration
Recent comparison: Report a rolling three- and four-season view
Non-playoff bowls: Excluded from initial calibration
FBS-vs-FCS: Separate Watch-only diagnostic population
Data timing: Use only information available before kickoff
```

Backtest reporting must show both the full approved period and recent-period
results. The recent view should carry more weight when evaluating production
readiness because transfer activity, roster turnover, and the current college
football structure can make older seasons less representative.

Every historical feature must be reconstructable as of the applicable pregame
snapshot. Final scores, later rankings, later injury information, and any other
post-kickoff data must not enter prediction generation or confidence
calibration.

### 11. Confidence Gates

Status: Approved for v0

```text
Official: FBS-vs-FBS side clears every validated model and data-quality gate
Lean: Directional advantage misses one Official gate or has a moderate downgrade
Watch: Preliminary or fragile signal, incomplete inputs, or a hard market cap
Pass: No actionable directional advantage
FBS-vs-FCS: Hard cap at Watch
Multiple downgrades: Apply the most restrictive cap
Grading: Report Official, Lean, and Watch separately
Numeric bands: Provisional until established by the approved backtest
```

An Official decision requires complete required inputs and no active downgrade
that caps the signal below Official. A signal must not be promoted merely to
fill a slate or satisfy a target pick count.

Lean and Watch decisions are model decisions and must be frozen, graded, and
included in performance reporting. Their records must remain separate from the
Official record so discovery performance cannot inflate the published Official
results.

Initial score bands may be used during development, but they must be labeled
provisional. Production thresholds require backtest support, documented
sample sizes, and approval through the release process.

### 12. Snapshot Cadence

Status: Approved for v0

```text
Scheduler: GitHub Actions
In-season cadence: Hourly
Idle behavior: Exit early when no relevant games require an update
Application behavior: Streamlit reads Turso and never creates snapshots
Pregame behavior: Decisions may change before scheduled kickoff
Lock point: Freeze the latest valid pregame snapshot at kickoff
Delayed game: Remains locked after its original scheduled kickoff
Postponed/rescheduled game: Unlock only after a confirmed new date and time
Results: Continue hourly updates until final
UI freshness: Display the latest stored snapshot time under the result count
```

Every supported market for a game must lock from the same final pregame
snapshot. The loader must not recompute a decision using live-game information.
Once locked, only status, result, grading, and other non-prediction fields may
change.

The current-slate UI must display snapshot freshness in the standard format:
`Snapshot as of: M/D/YYYY, H:MM AM/PM ET`. The timestamp must come from CFB
snapshot history in Turso, not from page-load time.

### 13. Performance and Export Rules

Status: Approved for v0

```text
Default reporting date: Today
Filters: Market, reporting window, model version, decision tier, confidence, outcome
Decision tiers: Report Official, Lean, and Watch separately
Win percentage: Hits / (Hits + Misses); exclude pushes
Pending and pushes: Display separately
Pass / No Edge: Exclude from graded records
Performance eligibility: Locked decisions only
Postponed / canceled / abandoned: Ungraded
Data authority: Turso
Export population: Must match the active report filters
```

Performance cards must show record, completed count, pending count, pushes, and
win percentage where a completed decision exists. A combined view may be
offered only if it is clearly labeled and does not replace the separate
Official, Lean, and Watch records.

The export must include the fields required to reconstruct and audit each
decision, including:

```text
model_version
slate_date
game_id
market
game
pick
decision_tier
confidence
score
result
stored_outcome
status
scheduled_kickoff
created_at
updated_at
locked_at
snapshot_status
source timestamps
data-quality flags
downgrade reasons
final score
```

The UI report and export must use the same Turso query population and filter
logic so their records and totals reconcile.

### 14. Production Release Gate

Status: Provisionally approved for v0; revisit before production

```text
Historical validation: Complete the approved backtest with leakage checks
Benchmarks: Define success criteria before reviewing final results
Baseline: Compare out-of-sample results with a documented baseline model
Live validation: At least four complete shadow weeks
Official sample: At least 25 locked and graded Official decisions
Lock integrity: Verify decisions cannot change after kickoff
Data audit: Verify schedules, final scores, grades, and snapshot timestamps
Reconciliation: UI totals must match equivalent filtered exports
Defects: No unresolved critical data or grading defects
Release controls: Document version, data contract, rollback, and limitations
Approval: Explicit owner approval before production scheduling or designation
```

The four-week shadow period and 25-decision Official minimum are provisional
starting points. They must be reviewed after the historical backtest and again
before production approval. Neither threshold authorizes release by itself.

Success benchmarks must be fixed before final backtest evaluation to prevent
retrospective threshold selection. Production approval should consider
performance, calibration, sample size, data reliability, and operational
integrity together.

### Interview Status

The v0 policy interview is complete. The owner approved hourly shadow-mode
scheduling on August 30, 2026; this does not designate model outputs as
production decisions.

## Experimental V0 Implementation

Implemented components:

```text
Primary source: ESPN public college-football endpoints
Optional enrichment: CollegeFootballData.com API
Markets: Full Game, Scoring Environment, First Half
Decision tiers: Official, Lean, Watch, Pass
History authority: cfb_model_history in the configured Turso database
Page behavior: Read-only from stored CFB history
Snapshot command: snapshot_cfb_slate.py
Workflow: .github/workflows/cfb-snapshot.yml
Workflow trigger: Hourly and manual
```

The workflow requires the existing `TURSO_DATABASE_URL` and
`TURSO_AUTH_TOKEN` secrets. `CFBD_API_KEY` is optional and enables enrichment
when present. The Streamlit page does not contact ESPN or CFBD and does not
create snapshots.

The initial rating and scoring thresholds are provisional development bands,
not production-calibrated thresholds. In 0.2.0-test, the missing material-
availability feed capped every non-Pass decision at Watch. The 0.3.0-test
monitored policy below supersedes that blanket cap.

The hourly workflow records the current ET slate and reconciles pending stored
snapshots over a 14-day lookback. Manual runs support a specific slate date.
Continue verifying schedule normalization, Turso writes, kickoff locking,
grading, current-slate cards, freshness timestamps, performance filters, ESPN
field coverage, response stability, and export reconciliation.

### 0.2.0-test Preseason Bootstrap

The baseline seeds each current FBS team from the previous season's completed
regular-season, conference-championship, and CFP results. Teams require six
usable prior games. End-of-season ratings retain 55 percent of their distance
from 1500, while offense and defense retain 50 percent of their distance from
the 26-point team baseline.

The preseason prior has 100 percent influence before a team's first current-
season game and declines linearly to zero after six current-season games.
Prior-season games never count toward the current-season history gate. Missing
or insufficient prior history uses league-average defaults and adds an
`Insufficient preseason history` downgrade. Existing thresholds and the
availability-based Watch cap remain unchanged.

### 0.3.0-test Monitored Tier Policy

Availability is still unverified and remains a visible, stored data-quality
warning. It no longer caps full-game sides or scoring environments by itself.
Projection formulas, inputs, confidence mapping, and tier thresholds are unchanged:

- Full-game sides: Official at a projected winning margin of at least 10 points;
  Lean at 7; Watch at 4; otherwise Pass. Official confidence is A from 14 points
  and B below that; Lean is B; Watch is C. These are model categories, not
  calibrated probabilities or advantages against a sportsbook spread.
- Scoring: Lean from a 7-point absolute deviation from the internal scoring
  baseline, Watch from 4 points, otherwise Pass. No Official scoring tier is
  introduced.
- First Half remains capped at Watch because it is not independently calibrated.
- FBS-FCS matchups, insufficient preseason history (fewer than six usable prior
  games), and fewer than three current-season games for either team retain the
  Watch cap for all signals. Pass is never upgraded by a cap.

The snapshot job and GUI share the 0.3.0-test model version. Market release and
market-comparison rules are unchanged. New eligible pregame records use the new
model key; existing 0.2.0-test picks and tiers are not rewritten or retrospectively
promoted. Started games without a new-version pregame snapshot stay untracked
under the new version. Reports retain distinct version groups, with older
records available through the All-model/release selectors.

### Market Forward Test

Market capture itself does not change the baseline. Each snapshot run independently fetches
ESPN summary `pickcenter` quotes for games whose scheduled kickoff is still
in the future and whose feed status is pregame. No quotes are backfilled for
started games or old snapshots. A quote failure does not block baseline writes.
The page reads stored quotes only; it never obtains new prices on page load.

Each context records source, named book/provider, collection time, spread,
total, available American odds, and moneylines. Collection time is not a
bookmaker publication time; the feed does not supply a reliable update time.
Missing odds remain missing, never assumed to be -110. ESPN favorite flags
determine home-spread orientation; an ambiguous spread is omitted.

`market_context` is additive to `cfb_model_history`, refreshes only while a
prediction is open, and freezes under existing kickoff locking. Each successful
pregame observation also appends the quote and contemporaneous model margin
and total to `cfb_market_observations`. Do not replace older observations or
reinterpret postgame prices as pregame data. A feed outage retains the last
saved context, whose capture time remains visible.
The context also freezes the model projections paired with that quote, so a
later feed outage cannot silently compare a newer baseline forecast to an
older observation while claiming they were collected together.

The fixed `projection-direction-v1` rule compares home-minus-away model margin
plus the home spread: positive favors the home spread, negative the away
spread. A model margin of LSU +2 versus LSU -4.5 therefore points toward
Texas +4.5, a 2.5-point projection difference. Projected total minus market
total determines Over/Under. Zero difference is not a selection. These are
experimental comparisons for all covered games, not new Official decisions,
confidence upgrades, calibrated probabilities, or recommended wagers.

`Model vs Market` in the CFB expander shows named teams, book, captured lines,
projection differences, available prices, and odds-implied break-even rates.
`Market Forward Test` under Performance exports frozen comparisons for the
selected model across all dates, independently of the baseline report filters.
Spread Cover/Miss/Push and total results use final scores and frozen lines;
baseline winner and scoring-environment grades remain untouched. Hypothetical
units assume one unit risked per comparison at the captured odds (no fees,
no staking optimization); missing odds have no unit return. Multiple books
and markets are separate comparisons, not independent betting opportunities.
Moneylines are archived, not selected or graded without win probabilities.

This is forward collection for next year's tuning, not a historical backtest.
There is no calibrated edge threshold or closing-line-value claim in this
release: the final captured quote is not guaranteed to be the closing line.

### Phase 1 Extension: NFL, NBA, CBB

The same collection, Metric/Value display, and forward-only reporting now
apply to full-game NFL, NBA, and CBB comparisons. Their existing baseline
weights, picks, confidence, grading, and workflow schedules are unchanged.
WNBA, NHL, MLB, MLS, and period-specific prices are deferred.

These three sports use additive `market_forward_snapshots` and
`market_forward_observations` tables alongside their existing history tables.
The key includes sport, game, baseline release, market release, model track,
and track version. Observations append; snapshots refresh only before start
and cannot reopen after locking. Missing prices or old completed games never
create retrospective comparisons. Pages only read stored data.

NBA/CBB prices pair with the initial stored forecast, not a recalculated page
forecast. NFL pairs with its stored pregame forecast and maintains separate
Baseline and Challenger comparisons. Challenger spreads require tracked
features; Challenger totals are disabled because the current automated inputs
do not independently forecast scoring totals. NFL schedule IDs are resolved to
ESPN IDs by Eastern date and home/away abbreviations, then the summary's event
ID, start time, and pregame status are verified before a price is accepted.

Result-only reconciliation settles saved comparisons from prior dates without
replacing quotes or modifying baseline predictions. It uses the saved ESPN
event ID and completed-game scores. Unavailable results stay pending. Even a
snapshot run with no games can reconcile older comparisons. Performance
exports cover all dates for the current baseline release and label the model
track/version; they are independent of existing baseline report filters.
The CBB workflow remains manual until separately approved for scheduling.
