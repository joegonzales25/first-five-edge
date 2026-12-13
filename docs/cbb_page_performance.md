# CBB Page Load Performance

The current CBB page still builds its slate in the app. This update reduces
unnecessary I/O without changing model weights, prediction storage, or grading.
Moving entirely to precomputed snapshots remains a separate change.

- Conference, confidence, and view filters run before last-five enrichment.
- Only visible cards request team schedules, with six workers and one request
  per distinct team/season. Frame updates remain on the main thread.
- Team schedules retain the existing 15-minute Streamlit cache. A failed
  schedule fetch leaves that team's history empty, without hiding the game.
- UI season loads reuse daily scoreboards older than two days in six-hour
  cache epochs, bounded to 256 entries per process. Recent days are fetched
  normally. Errors are not cached, and cached payloads are copied before use.
- The scheduled snapshot workflow does not opt into this historical-day cache.
- UI database reads are cached for two minutes. Sidebar summaries and report
  splits reuse the same release-scoped rows rather than fetching history again.
- Current-slate reads filter the date in SQL, supported by a date/release index.
- Snapshot freshness continues to come from stored history, not page-load time.

Server logs use `CBB load stage=<name> elapsed_ms=<milliseconds>`, including
page total, sidebar summary, current slate, stored slate, conference metadata,
last-five histories, card rendering, and history queries. These are server-side
measurements, not browser paint or network transfer timings.

## Controlled Validation

With 40 mocked team schedules at 50 ms each, serial fetching took 2.089 seconds
and six-worker fetching took 0.373 seconds (5.60x for this component). A mocked
42-day scoreboard history required 42 cold requests and three on repeat in the
same cache epoch. These are not production page-load benchmarks.

Cold starts and epoch expiry still require a full history fetch. Large unfiltered
slates still render all card/expander content. Inspect deployed timing logs
before deciding whether the next change should be snapshot-only loading,
pagination, or genuinely on-demand analysis rendering.
