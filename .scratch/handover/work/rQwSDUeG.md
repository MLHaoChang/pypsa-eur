# Builder: studies that read a campus with switches (open-parts part 5, and part 3)

Role: builder, session_01G7qCuk8xvhhwBkrQwSDUeG.

## Tasks and PRs
- Part 5 of `.scratch/switches-leftover/open-parts.md` in its order 5a to 5f, part 3 between 5b and 5c. One PR at a time.
- **#3617** "Harmonic impedance scan reads a campus with switches (part 5b-1a)", branch `claude/switches-harmonics`,
  head `ea6c7530747a982b1d0903c38f3aabc08bd14a85`, label `lands-in-batch`. Not in a batch yet.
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
State of 2026-12-31 08:55 UTC.
- #3617 at ea6c7530: GK GridSpine OK, Security OK, UX OK, all posted on the PR at this head. Second pass engine
  asked, open. CI has no failure.
- The merge lead put #3617 behind #3383 and #3606 in batch 89; they clash in `gridspine/drivers/campus_study.py`,
  `gridspine/static/harmonic_scan.py` and `tests/gridspine/test_switches_refusals.py`. I join (merge once, push)
  only when the merge lead names #3606's final commit. Until then no push.
- Resolution tried locally against #3606 @d72399c1c25c82711a45a33d1c9e90467730b812, not pushed (268 engine
  tests pass on it): in `harmonic_scan_campus` take #3606's `states(...)` and `merge_states`, with
  `hs.campus_scan(here, ..., should_stop=should_stop, most=hs.MAX_SCANS // len(found))` in place of
  `impedance_scan(here.net, ...)`; in `harmonic_scan.py` keep both blocks, `campus_cases` without
  `refuse_built(campus, all_periods=True)`, new keyword `most` on `campus_scan` and `_not_scanned` so that the
  sentence names the real limit; in the guard test the union of `KNOWS`, and `campus_cases` out of `ALL_PERIODS`.
  Still to add then: a test for build years beside switches. GK GridSpine is told and must see the result.
- UX points that can wait (next slice): keep the notes that "(the notes say why)" points to first in the
  50-note cut; say where all rows can be found.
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
