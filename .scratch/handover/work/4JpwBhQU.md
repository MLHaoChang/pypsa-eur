# 4JpwBhQU: builder, GridSpine 02/03 and the frequency cuts

Session `session_01G7qCuj9ozngtj74JpwBhQU`. State: 31 December 2026, 10:45Z. The session ends after this note; everything below may be taken over.

## Done
- #3468 (E8-35, old frequency cuts say which site they were found for): merged 31 December 07:06Z, head 37b1d54195aac02c4d2ad7884562753035bee9eb, merge ff59b506bf6d4fa0b11e5d07563dc5af665433b9.
- #3453 (grid study copy tests): merged.
- All checkouts looked through: nothing worth keeping is unpushed, no stash. The two test commits left on a local branch are on master as 9f95bf137b and 70b2fa9efe.

## Open 1: GridSpine 02, the campus file follows the solve (paused, no PR, no reviews)
- Branch `claude/gridspine-coherence-02-wip` @828bd76f11aaf99fa06d243135072df31bb00b53 (same commits on `claude/gridspine-coherence-02-03-campus-follows-solve`). Holds master 21fe9b3ec3. The owner's pause (USAGE-PRIO-1) runs until 4 January, 17:00Z.
- On that branch, in `.scratch/gridspine-coherence-2026-12-22/`: `handoff-02-03.md`, **last section first** (state of 29 December; older sections are history); `pr-body-02-draft.md`; `tests-02-files.txt`; `mutant-driver.md`. The rules of the merge are in the docstring of `gridspine/producers/campus_merge.py`; conditions K1 to K5 and the owner's decisions are in issue 02.
- Next steps, in order:
  1. Merge master once. Trial on 31 December with master 20b89ef806 (1,832 commits ahead): four files conflict: `harness/catalogue_tools/campus_electrical.py`, `services/campus_electrical_service.py`, `services/campus_island_cuts.py` (backend), `src/api/campusElectrical.ts` (frontend). #3468 is on master, so 02 lands second and must stamp `found_for["campus"]` again for what the campus file takes from a solve, as `_restamp_campus` does; otherwise the search's own cuts read as old.
  2. All files of `tests-02-files.txt`, one process each. Only six backend files have passed since the last fixes (listed in the hand-off).
  3. Mutants on the five modules named there; none has run since the merge.
  4. `scripts/coord/prepush.sh`, then the PR (over 1,500 lines: say so; list who reads the unit kind, K4).
  5. Reviews: GK A2, GK GridSpine, second pass, Security, UX. One question for GK A2 is in the hand-off (files written by hand).
  6. The PR's number to issue 24, the load-kinds session and the value-sources session.

## Open 2: 03, after 02
Not started. Most of it is on master through `services/campus_island_sync.py`. Plan first, to GK GridSpine and GK A2.

## Open 3: small follow-up to #3468 (not started, no branch; start from master)
Not checked against today's master: see first what #3516 already did.
- `cut_origin._island_digest`: a damaged `island_config.json` counts as another version of the site. It must read "origin unknown". UX's sentence is in the UX comments on #3468.
- `CampusIslandCutsSection.tsx`: the question before a new search says "without the cuts in force now", also when none is in force.
- A cuts file that cannot be read: plain words with a next step (UX). The details went to the coordinator by message.
- The assistant's card for a new search must say that the old cuts go.
- Reviews: UX, GK app, GK GridSpine; the head also to Security.
- Larger, own issues on master in `.scratch/old-frequency-cuts/issues/`: `01-studies-of-a-changed-site.md` (ready for an agent), `02-the-cuts-file-has-no-lock.md`.

## Open 4: the rest of the cuts package, waits until cleared
- E8-39, cheapest cuts. Rules: go on until it gets no cheaper; start also when only failures remain that no cut can fix, unchanged, and do not call that design passing; run every check again after a cut is loosened; keep the best design; stop on cycles, abort or the time limit; raise `MAX_TRIALS` (3). "Proven" needs a lower bound, else the words are "cheapest found".
- E8-34: not started.

## Findings
- Saving a project after `drop_a_plan_with_gaps` (`services/solver/earlier_results.py`) failed on master of 30 December: it sets a bool on the network that netCDF cannot store (TypeError). Reported to the coordinator for E1-62's builder; not checked since.
- "GUI backend affected tests" reaches its 120 minute limit when the selection is close to the whole suite (five PRs, 31 December); the summary is then red, also without a failed test. Reported.
- When `tests/test_engine_chain.py` is next touched: soften "never taken from another answer of the app".

## Test environment
- The container's venv has HiGHS 1.14.0; the repository asks for `highspy ==1.16.1`. With the old one `test_eh_staged_hubs`, `test_template_finance_defaults` and `test_whole_numbers` fail for no fault of the code. `test_harness_provider_parity` needs `requests`; `tests/gridspine/test_packaging.py` needs an installed `gridspine`.
- On 37b1d54195: 176 affected backend test files pass, one process each: `PYTHONPATH=<highspy 1.16.1>:<worktree>/pypsa-gui/backend:<worktree> python -m pytest -q -p no:cacheprovider tests/<file>.py`. `prepush.sh` PASS.

## Files only I should change
None any more.
