# Details for the later reliability work

Belongs to `YcgFCnWjQ.md`. Nothing here is started. PR 2 and PR 3 were on hold until 4 January 17:00Z.

## Small tests to add with the next change to the same code (never a push of their own)

- `range_certificate._open` takes off `feeder_text` (GK A2, 30 December; no test notices when it doesn't).
- `critical_feeders.bound_undrawn`: a `lole_ci` of `[3.0, None]` keeps `None`. The fix is on master, its test isn't.
- The division by years in `mc.Fleet._yearly` (`plan.left`).
- `single_feeds._Plan._replaced` (second pass): `beyond`; a second round with everything built; each load on its own; `around=b`.
- Two small tests the second pass asked for on #3326 (see its comments).

## Ideas and leftovers

- **Faster draws:** `mc`'s inner `gate` works out the stores' shared limits for every draw, also where a draw lacks nothing. Doing it only for draws with `need > 0` should give the same bits. Measured on the harness pilot's site: `gate` takes 151 of 429 s.
- **24-hour limit** in `enough_draws.draw_plan`: measured 2,000 draws x 876,120 steps, both starts: 1,031 s.
- **Issue to write:** separate summer and winter stretches with a large store read "missed" though the real year is far better; should read "not decided" (goal 300, design 401 to 889 h/yr, real about 16).
- In a loop, an import that counts in no time step and charges nothing has no "not counted in any time step" note (#3378's code does the same; told GK A2, who asked for no change).
- UX, on-grid studies: take the chosen set's `drawn.start_unknown` into the list too.
- UX, optional, #3508: "Without the hours that feeders alone take, the baseline LOLE is 0.01 h, at or below the resolution floor (...)".
- `single_feeds.py`: use `supply_reach.py` (#3368) instead of its own way.
- After #3473: `scope_statements._unmarked_grid_links` should use `demand.loads_in_service(n)`.
- #3390's gas line must stop all units of a plant at once: whoever lands second.
- #3164 and #3299 both change the `raise_upper_end` lines: whoever merges both first adds a test with a staged site.
- E4-25 (front), E4-33 (rank C), and e4-56c, which has to land before a page shows its figures.
- E4-23's issue file (status line to update when it starts) is in `.scratch/engine-check-2026-12-22/issues/`.

## E8-28 and E8-29 (solved size of fixed assets)

Branch `claude/solved-size-of-fixed-assets` @219419d14a, pushed, no PR. E8-15's work lands first (`copt.solved_size`, `dispatch_status`, `sized_by_solve`, `note_zero_sizes`, meta `assistant_solved_to_zero`, `scr_gate._solved_assets`; fix of `activity.vintage_breakdown`). Then: merge, put the `solved_capacity` check back, affected tests, mutants, review, prepush, PR.

## PR 2, E4-01: outages of small units in the outage table

Branch `claude/reliability-small-units-wip` @1b894fa62479c1e5c54b01e0f385c615efe972b9. Written before #3450's group landed, so it needs a large merge (E7-02, E4-13, E4-56: `table_step`, `block_fleet`, `_HourlySum`). Left:

- Review points: the sentence in `correctedStudy.ts`; the export caption in `EhReferenceDesignPanel.tsx`; the order note in the FMEA CSV; the table's rounding sentence in `study_report`; `by_period` only raises higher ends; unread payload fields `delta_eue_range_mwh` and `range.lolp_max`; E4-05: new reports from an old study in `routers/reports.py`.
- Question to GK: fleets with whole MW have no tolerance of 1e-6 MW.
- 21 planted faults in `copt.py` were not caught, most at exact limits. Judge first: `copt.py:348 mass <= 0.0` turned round, 343, 347, 456, 1407, 1408 (lines of this branch).
- PR text: E4-01 and E8-37, the limit of 500,000 sums and why, the nine templates before and after, pictures with real figures. It adds `MC_REVISION`.

## PR 3, E4-04: a range when no shortfall was drawn

Branch `claude/reliability-no-shortfall-range-wip` @b27f8c9355470a38cfa362d15f809cd9c3ebafa7, on PR 2. New module `mc_range.py`. #3450 has since changed how ranges are made, so check first what is still needed. Coverage measured before that: at most 10 of 300 outside.

- GK A2's tests: one per input (import, common cause, shared feeder, step length, step weight, periods, maintenance) with frequent outages, 20,000 draws, table and draws within 1 %; every shipped template with a valid table within 3 standard errors; nine mixes with the engine.
- To tell GK: two areas use the table; the upper end is never below the mean; the lower end uses its own variance.
- Then: readers of a missing upper end, a higher draw limit, the table up to 4,000,000 sums when a goal lies between its ends, reason fields, the words below. Owner question, through the coordinator: drop "one more draw like the heaviest" from `lole_verdict`?

UX's exact words (from my notes, December):

 1 with interval beside: value "No shortfall seen", then "95% CI 0 – 0.38 h/yr". No interval: "No shortfall seen, below 0.38 h/yr with 95% confidence". Never bare 0.
 2 tooltips (keyboard too): "The upper end counts outages that no draw contained, from the outage table." / "... from 100,000 further draws without batteries." + (if GK confirms batteries out can only raise it; he did: E[x]<=E[z]) "This is on the safe side."
 3 "With 500 draws the upper end cannot fall below 0.38 h a year, so a goal of 0.1 h a year cannot be confirmed. Use at least 2,000 draws." / unknown: "Use more draws." / past the limit: "Even 10,000 draws, the most the app allows, cannot confirm it." Energy same, MWh a year. (NB further draws must then scale with draws, so the sentence is true)
 4 "Only the upper end of the range is above the goal. More draws can narrow the range."
 5 "No upper end: without batteries, the simulation gives 12.3 h a year and the outage table 9.8 h, more than chance explains. The error is in the app, not in your project. Do not use this result to confirm a goal." warning colour, visible on page.
 6 PR1 mark unchanged. b) Guided card: "No shortfall in the simulation. Up to 0.38 h a year cannot be ruled out (95% confidence)." c) 3 and 4 beside verdict in both modes, one at a time; 3 wins. Report, workbook, chat same words; workbook value cell number or empty, text own cell. 3,4,5 from reason FIELDS. Release note: some goals change met -> not confident, why. Pictures: none seen (Guided card + Expert panel), text 3, text 5, old study; one dark; <=800 px. If owner keeps the "one more draw" pass, verdict names it: ask UX for words.
PR2 survivors to line ~1412/1725 judged; tests added (cap, never-failing, slack, two ranges), probability_of removed. mutants from line >1725 still to judge (mut_copt.txt; run is on 8a.. older commit).

## Kept for reading only, replaced by merged or open PRs

- `claude/site-shortfall-one-result-wip` @d7a8a2d552455e8744ecd20c0e8eb195f1d6b613: first try of E4-13, replaced by #3470 and #3484.
- `claude/no-met-with-a-feed-left-out-wip` @1e748a178107e32b5a1260bae64a9959903f069c: first try of part 2, replaced by #3497.
