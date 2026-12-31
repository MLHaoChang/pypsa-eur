# WndJ6jns: second pass (18), engine and grid

Session `session_01G7qCuo2Nt1LAKgWndJ6jns`. Reads PRs independently of the gatekeepers, runs tests, plants faults. Pushes no code; verdicts are PR comments that start with `SECOND PASS OK @<sha>` or `SECOND PASS NOT OK @<sha>` and end with `Reviewer: WndJ6jns`. State: 31 December 2026, 07:56Z.

## Read, reads right, OK when the tests here are through (no verdict on GitHub yet)

| PR | Head | What was read | Still open here |
|---|---|---|---|
| #3606 | d72399c1c25c82711a45a33d1c9e90467730b812 | whole; last commit (cheaper purchase set aside for a cable nobody judged keeps the joint result unfinished) | 4 grid test files and 7 planted faults on this head. On 5c16fe62 nine grid files and 3 app files pass; planted faults there: see below |
| #3296 | bb3c3b940b7f48aa03e0ebf72a8925bebe5c810b | the merge of master (6 files by hand) and the one test commit; both sides kept | all 11 frequency test files and 4 app test files pass; 6 planted faults run |
| #3430 | a038711ff86b14b0d7384fa6ae2701de2acdd1ec | the one commit since 7776e15c | 7 app test files. Page tests pass (24) |
| #3224 | d82df88950985aa3f9e49b067be529c923ae0859 | the merge of #3383 (4e799818) and d82df889 (no bay for a branch that stands in no period) | 7 grid test files, 6 planted faults |
| #3408 | d7537fab39fca056b1ee4276a489026d94d4632c | whole; both earlier asks are fixed (own run: 24 MW with 2 MW of losses in each layout, 20 MW without) | 12 app test files, 9 planted faults |

Two small notes for the OK of #3430, no blockers: a repair time of 1e19 h and more gives 0 without a flag (the ceiling should always hold when 40 repair times are more than `MOST` periods); `_ceiling`'s `long * demand.max()` can be below the real loss with batch output, small demand and a restart time, reached only at a repair time under 1e-4 h.

For #3224: `tests/template_names.d` of #3383's head 74738c12 is needed with it, else `test_edit_card_reports.py` reads the old line.

For #3606 at 5c16fe62: one planted fault is not caught so far, a cable that is switched off counted as not judged.

## NOT OK on GitHub, waiting for a new head

- #3615 @285bdfcc2d9f90ecdda739382243f2e6e18daf2a (its new head a9300e0c is not read yet): four asks (guard follows the settings instead of the run; losses after a flow alone; a period without a converged snapshot shows 0; a sentence of the report). Next head: read only the new commits, then plant faults (not done yet).

## OK given today (they stand while the head does)

#3608 624492bf, #3613 876623d5, #3327 ac702d04, #3269 fae7f4f7, #3383 74738c12, #3614 6f2d5907 (gate file, exact head), #3618 68822175, #3623 60c4a92d, #3600 c1dc3027, #3295 290baf48, #3401 8259b633, #3601 4bc584b4, #3315 b73c9abe, #3607 62ee4318, #3602 6034c8c8, #3306 08db73d8, #3256 4c89794a. The verdicts are on the PRs.

## Findings that are not on GitHub

- **#3416 @474cfde3cea3dd51896de4636497e5febf946eef (parked), would be NOT OK:** (1) the MIP gap field saves another value than typed: 0.02 gives 0.0102, 0.005 gives 0.01005; keep the typed text until the field is left. (2) `starts_flags.reach` raises on damaged stored flags or gives nan, so the sensitivities do not start. Small: `precisionNote` lists steps of unknown precision under "move the NPV by less".
- **#3108:** `psse_status.json` claims EMT windows when the EMT pack is refused.
- **#3276 @e2faf134:** wanted a note on a relay without a NO side and on two values of `relay_sensitivity`.
- **#3556:** the figures with measured load are not recalculated here; the data needs a repository that this session may not read.
- **Test gaps, low priority:** #3385 (a pocket keeps its mark; "missed where open"), #3541 (`eh_study._stage_levers` base design; fuel shortfall while "held"), #3374 (`years_read_otherwise` with an unreadable file), #3351 ("no study pin", "later looks forgotten"), #3383 (a branch with a build year and no end of life).

## Waiting for others

- New heads of #3385 and #3404 after #3295; join passes for #3448, #3455, #3243 with #3276, #3272 on #3256.
- Task 09 (stored undo): seven points on the plan were sent to its builder (…NKQeaV). Task 83 (planned stops, restart time): nine points sent to its builder (…jYn3nW2). First PRs of both not here yet.

## How the tests are run here

`pytest` with `PYTHONPATH=<worktree>/pypsa-gui/backend:<worktree>`, HiGHS 1.16.1, one file per process, two groups at once. No `tsam`, so five tests of `test_sizing_loop_runner` skip. `test_packaging_requirements.py::test_every_unguarded_third_party_import_is_pinned_for_the_build` always fails here, for a reason of this machine.

No files only this session changes; nothing of code is unpublished.
