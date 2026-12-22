# CFB Bowl Coverage

Effective December 22, 2026, the CFB snapshot includes non-playoff FBS bowls
alongside regular-season games, conference championships, and CFP games.
This supersedes the initial non-playoff bowl exclusion in cfb_edge_detector_v0.md.
Existing FBS membership checks remain in place; FCS-only postseason games are
not added when classification data is available.

The baseline formulas and confidence thresholds are unchanged. Bowl cards carry
an explicit warning that roster availability, opt-outs, transfers, and coaching
changes are unverified. These are not numerical model adjustments.

New snapshots store Game Scope as Regular Season, CFP, or Bowl. Conference
championships reported as regular season remain in Regular Season. CFP is
identified from playoff keywords in postseason notes; other postseason games
are Bowl. Legacy rows without scope are Unknown, not retroactively inferred.
Both Model Results and Model vs Market reports offer a Game Scope filter and
include the scope in detailed exports. Existing locked predictions are unchanged.

Deployment alone does not create snapshots. The hourly CFB workflow must run
with the updated code and production credentials. It can also be dispatched
manually for the desired date. The page continues to read stored snapshots;
it does not generate forecasts on page load. Games first observed after kickoff
retain existing locking rules and cannot become retrospective pregame picks.
