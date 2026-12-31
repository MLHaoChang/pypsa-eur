# 2ue6J6NF: Build, server crash with network files; critical bus; PSS/E event cases

State 31 Dec 2026, 10:50Z. Session `session_01G7qCum9vVyksz32ue6J6NF`. The session ends; **#3448 needs a new
owner**.

## Tasks and PRs

- **#3448** (DC study chain 47, PR 3: system-event cases in the campus run's PSS/E packs), branch
  `claude/dc47-psse-system-events-pr3`, head `bb2b00ffe4f95298570cfc9401c3e2a4aa34d2a6`, base `master`. GK GridSpine,
  Security and second pass (18) OK at this head. It **conflicts with master** in `gridspine/drivers/campus_study.py` and
  `gridspine/handoff/campus_bundle.py`.
- **#3186** (critical bus carries the IT load), branch `claude/e6-04-critical-bus-carries-the-it-load`. My last head is
  `7ecf71cfccf50c903a13447fbf99dcb6aa54c0d5`, with OK from GK A2, UX, Security and second pass. The merge with master and
  the head `6dc9ceeb04164c575ddebc043e21413de6559956` (10:46Z) are another session's (`...N6b8zK`), and so is the PR now. I have not
  read or tested that head.

## Done

On master: #3122 #3128 #3149 #3214 #3373 #3379 #3421.

## Unpublished

Nothing. Two small scripts are on `claude/dc47-psse-system-events-pr3-wip` at `02db7f35f3708a47f00d9ecf3b9d49bb05a13a7c`, under
`.scratch/dc-template-study-chain/tools/`. Every checkout was looked through at 10:46Z: what is left
there are test merges, faults planted for tests and early forms of #3122 and #3379, all replaced by what is on master.

## Next step for #3448, for its new owner

The merge lead wants one join with master, late, when they name the PR. In that join:

1. Solve the two conflicts (still these two against today's master). Not started.
2. #3383 (open, 74738c125a) is not on master yet. If it is by then: `campus_bundle._dispatch_point` must put the campus into the dispatch point's period, as
   #3383 does for the other steps. Without it a RAW can hold a branch that is not built yet. If #3448 lands first, #3383
   needs this change. GK GridSpine (12) wants to see it.
3. Add the four tests second pass (18) asked for (PR comment, 30 Dec):
   - `campus_study._dispatch_hours`: a site with two periods and different loads in the same hour (the important one);
   - `campus_electrical_service`: the job hands its stop to `_psse_bundles`;
   - `campus_electrical_service`: the reason of a refused case does not show the run's folder;
   - `campus_bundle._fewest`: the 0.1 % rounding of a unit.
4. Ask GK GridSpine (12), Security (15) and second pass (18) again: all three named these files.

## Later, no PR yet

- Issue 28: the job builds the cases and reads the series. Security (15) wants S4 there, and a length limit on the joined
  reasons in `system_cases_error`.
- Issue 89: model the running units of a genset. Issue 82: items 1 to 4.
- A crash trace for the start of the real app; only the test server has one (#3379).
- `gui_streamlit` still asks GitHub for updates when it starts; #3373 left it out.

## Measurements and local tests

- #3448 at bb2b00ffe4: `python -m pytest tests/gridspine/test_psse_*.py tests/gridspine/test_psspy*.py
  tests/gridspine/test_zx_xdpp.py`: 1,119 passed. The whole `tests/gridspine` ran two commits of fixes earlier: 11,004
  passed, 7 failed, 6 of them fixed since, 1 from this machine's environment. The 214 app test files on the campus, PSS/E
  or read-back: no failure (before the last commit).
- Cost at the caps, `eh_datacenter_staged`, 504 solved hours: one pack 1.0 s and 1.8 MB (0.4 s and 0.1 MB without cases);
  four packs 3.9 s and 7.3 MB. `measure_system_case_caps.py <template> size|packbase|pack|base|run <folder>`; the folder
  holds `<template>/network.nc`, the solved project.
- #3186 at 7ecf71cfcc: 2,874 tests around the review, Compare and the gate passed, 1 failed that
  failed on its base (batch 49) too: `test_every_way_of_a_project_into_gridspine_is_known`.
- #3421: all 1,583 backend test files of batch 49 with the lock in the guard: 50,242 passed, 1 failed (shortened Git
  history of this machine). `netcdf_two_threads.py 60` crashed 7 of 7 times without the lock and 0 of 10 with it, with the
  PyPI netCDF4 package; with the CI build it did not crash even without the lock.

## Files only I should change at the moment

None. Whoever takes #3448 has `gridspine/handoff/psse_system_cases.py` and the parts for system cases in the files above.
