# The unit trip (E3) should try every source, not only the largest loss

Status: ready-for-agent

E3 trips the source that loses the most power. Losing a smaller one can be worse, because its response (inertia, droop, room) goes with it. Found by GK GridSpine on #3124: in 119 random hours on one test campus 63 passed E3, and in 11 of these losing the battery instead fails. The rule before #3124 passed all 11 as well.

Wanted: run E3 for each source (one unit of a genset of known unit size, UNIT-TRIP-1) and let the worst decide, as the hub solve already has one row per source. The row keeps naming the source that tripped.

- `gridspine/static/frequency.py`: `largest_trip`, `_start_events`, `_keep_running`, `_event_run`.
- Test: the review's case, a battery with less output than the genset, whose loss leaves too little response.
- Cost: one more simulation per source and island hour; measure on the staged templates.

## 2026-12-31: built

E3 runs every source's trip (`unit_trips`) and the worst is the row: failed before not judged before passed, then the
one nearest a limit over every judged value (`Verdict.closest`), then the larger loss, then the name. The row's `tried`
says for how many sources it fails. Sources alike in everything but the name run once. The whole-genset trip stays a
comparison. `gfm_settings_campus` takes every source's trip as a case (`every_trip`). `EVENT_RULE` is raised, so stored
results read as out of date. Tests: `tests/gridspine/test_unit_trip_every_source.py`.
