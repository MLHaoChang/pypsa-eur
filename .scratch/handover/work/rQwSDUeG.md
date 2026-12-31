# Builder: studies that read a campus with switches (open-parts part 5, and part 3)

Role: builder, session_01G7qCuk8xvhhwBkrQwSDUeG.

## Tasks and PRs
- Part 5 of `.scratch/switches-leftover/open-parts.md` in its order 5a to 5f, part 3 between 5b and 5c. One PR at a time.
- **#3617** "Harmonic impedance scan reads a campus with switches (part 5b-1a)", branch `claude/switches-harmonics`,
  head `f354a82155bbe4a07641de479fb7e9329090af7a`, label `lands-in-batch`. Reported ready for batch 89.
- Branch `claude/switches-purchases-plan`, head `8daeff4c36cbeed6c60770571605dbb5b0c67d64`: only
  `.scratch/switches-leftover/plan-5a.md` (plan for 5a, with GK GridSpine's GO and its 14 conditions). No PR.
- `.scratch/switches-leftover/plan-5b.md` is on `claude/switches-harmonics` (plan for 5b, GK's GO, 14 conditions).

## Done
- Plans 5a and 5b written and passed by GK GridSpine. 5b is first because 5a touches files of #3256/#3272/#3336.
- #3617: the scan runs over every allowed switch position (also those allowed only with one element out),
  limit 512 scans, rows carry `position`, nothing reads clear while a position is not scanned, Abort works,
  at most 50 notes and 200 rows to the page. Without switches the scan is byte-identical (table in the PR body).

## Unpublished
Nothing. Both branches are pushed; the main checkout is clean.

## Next step, and what I wait for
State of 2026-12-31 about 10:25 UTC.
- #3617 head `f354a82155bbe4a07641de479fb7e9329090af7a`: ea6c7530 merged once with #3606
  @b89ff885ec19156843d18e7db4b4a0268b030ed6 (named by the merge lead), plus 9b6fd3fd (notes capped once, for
  GK) and f354a821 (a note of one network state names it, for the second pass).
- GK GridSpine, UX, Security and second pass are all OK at this head, posted on the PR. CI on the head passed.
- "Ready for batch f354a821" is sent to the merge lead. No push to the branch after this. It lands with or
  right after #3606 in batch 89.
- `scripts/coord/premerge.sh 3617`: every section passes up to "code overlap tests", which did not finish here
  (stopped by the 30-minute limit at 6% with no failure; the branch holds #3606, not on master yet). The merge
  lead knows; run it in slices if asked.
- The merge carries `harmonic_scan.states_scan` (each state of the network in its own switch positions, the
  512 limit shared) and `positions_with_one_out(absent=)`. Known gap with its issue on the PR branch:
  `.scratch/switches-leftover/issues/01-absent-branches-in-other-studies.md`.
- UX points for the next slice: keep the notes that "(the notes say why)" points to first in the 50-note cut;
  say where all rows can be found; name whole states not scanned (at most five), singular for one; "in the
  normal switch position" instead of "normal:"; say a note once when it is the same in every state.
- Then 5b-1b (harmonic filter and emissions read the positions), 5b-2 (sub-synchronous scan, unit interaction
  factor), part 3, 5c to 5f. 5a code only once #3336, #3224, #3383, #3606 and #3239 are on master.
- For the owner, through the coordinator, with my next message: list GK's bay assumption for 5a (a tie has one
  bay at each bus, a coupler one in all, a transfer switch one at each source bus and none at the load bus).

## Findings not on GitHub
- 5b-1b: `harmonic_filter._sweep.peaks` (about line 777) is the only reader that groups scan rows by case and
  capacitor state; it must group by position too. `filter_range.py` (about 234) drops NaN injections silently.
  `campus_study._trafo_z` compares raw bus indices and must compare joined nodes. Do not add `position` to
  `hf.SCAN_COLUMNS`.
- 5b-2: `subsync_scan.judge` and `ssti_uif.judge` read NaN as "clear"; both must read "not evaluated".
  `ssti_uif.campus_uif` refuses switches; its `islands` path stays refused until 5d.
- 5a spots: `campus_invest.py` (`refuse_built` twice, `study_from` fault levels, `_failures`, `_compliance`
  cable_loading, `_needs`, `_too_small`) and three places in `campus_milp.py`. The builder of #3336 asked to
  keep away from the needs loop and `_investment` until #3336 is on master.
- Never run `ruff format` on `gridspine/static/harmonic_scan.py`, `gridspine/drivers/campus_study.py` or
  `campus_electrical_service.py`: they are not formatted on master and the whole file would change.
- Mutation runs go in a detached worktree; the tool changes the source in place.

## Measurements and local results (at ea6c7530 unless said)
- `python3 -m pytest tests/gridspine/test_switches_harmonics.py tests/gridspine/test_campus_series_capacitors.py
  tests/gridspine/test_harmonic_scan_campus.py tests/gridspine/test_harmonic_scan.py
  tests/gridspine/test_harmonic_filter_campus.py tests/gridspine/test_switches_study.py
  tests/gridspine/test_switches_refusals.py tests/gridspine/test_switches_campus.py -q -p no:cacheprovider`: 383 passed.
- In `pypsa-gui/backend`: `python3 -m pytest tests/test_campus_switches_run.py
  tests/test_campus_scan_and_grid_code_since_run.py -q -p no:cacheprovider`: exit 0.
- In `pypsa-gui/frontend`: `npx vitest run src/pages/CampusHarmonicScanSection.test.tsx`: 14 passed;
  `npx tsc --noEmit -p .`: clean.
- `scripts/coord/prepush.sh`: ruff, tsc, contract pytest, route parity, control matrix, contract vitest pass;
  the mapped backend tests are cut at 600 s without a failure (CI covers them).
- Nine templates, master 01dbd662b against bca6f7c43: scan, envelope and resonance files hash-identical in every
  cell (982 scan rows, 50 envelope rows, 0 resonance rows each). Later commits change only the path with switches.
- Mutants on harmonic_scan.py at 9c0019108: 93, 88 killed, one more killed by a later test, 4 equivalent.
- 6 ms a scan on the five-bus test campus. Security measured 0.16 s, 1.6 s and 9.7 s a position at 54, 154
  and 404 buses.

## Files only I should change now
`gridspine/static/harmonic_scan.py`, `gridspine/static/switches.py` (`in_position`, `study_positions`),
`tests/gridspine/test_switches_harmonics.py`, `pypsa-gui/frontend/src/pages/CampusHarmonicScanSection.tsx`,
and the harmonic scan parts of `campus_electrical_service.py` and `gridspine/drivers/campus_study.py`.
