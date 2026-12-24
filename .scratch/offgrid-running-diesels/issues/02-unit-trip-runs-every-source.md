# The unit trip (E3) should try every source, not only the largest loss

Status: needs-triage

E3 trips the source that loses the most power. Losing a smaller one can be worse, because its response (inertia, droop, room) goes with it. Found by GK GridSpine on #3124: in 119 random hours on one test campus 63 passed E3, and in 11 of these losing the battery instead fails. The rule before #3124 passed all 11 as well.

Wanted: run E3 for each source (one unit of a genset of known unit size, UNIT-TRIP-1) and let the worst decide, as the hub solve already has one row per source. The row keeps naming the source that tripped.

- `gridspine/static/frequency.py`: `largest_trip`, `_start_events`, `_keep_running`, `_event_run`.
- Test: the review's case, a battery with less output than the genset, whose loss leaves too little response.
- Cost: one more simulation per source and island hour; measure on the staged templates.
