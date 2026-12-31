# WndJ6jns: second pass (18), engine and grid

Session `session_01G7qCuo2Nt1LAKgWndJ6jns`. Reads PRs independently of the gatekeepers, runs tests, plants faults. Pushes no code; verdicts are PR comments that start with `SECOND PASS OK @<sha>` or `SECOND PASS NOT OK @<sha>` and end with `Reviewer: WndJ6jns`. State: 31 December 2026, 08:15Z.

## Read, reads right, OK when the tests here are through (no verdict on GitHub yet)

| PR | Head | What was read | Still open here |
|---|---|---|---|
| #3606 | d72399c1c25c82711a45a33d1c9e90467730b812 | whole; last commit (cheaper purchase set aside for a cable nobody judged keeps the joint result unfinished) | 4 grid test files and 7 planted faults on this head. On 5c16fe62 nine grid files and 3 app files pass; planted faults there: see below |
| #3224 | d82df88950985aa3f9e49b067be529c923ae0859 | the merge of #3383 (4e799818) and d82df889 (no bay for a branch that stands in no period) | 6 planted faults; the grid test files pass |
| #3408 | d7537fab39fca056b1ee4276a489026d94d4632c | whole; both earlier asks are fixed (own run: 24 MW with 2 MW of losses in each layout, 20 MW without) | 12 app test files, 9 planted faults |
| #3615 | c5b48524606803a72ddba60a50588c27ea29282c | whole; my asks at 285bdfcc and a9300e0c are fixed; 157 tests pass; own run of all results routes right | 9 planted faults |
| #3617 | ea6c7530747a982b1d0903c38f3aabc08bd14a85 | whole; 400 random networks agree with my own node calculation; page tests pass | grid and app test files, 7 planted faults. Remark for the OK: `grid_checks.SCREENS["Harmonics"]` does not know "not evaluated" |
| #3622 | 4851ff3a9cb7b49fdf3dfc58b5126f2a9ee1b3cb | whole; 1,390 random event lists agree with my own queue | test files (run on #3626's head) |


For #3224: `tests/template_names.d` of #3383's head 74738c12 is needed with it, else `test_edit_card_reports.py` reads the old line.

For #3606 at 5c16fe62: one planted fault is not caught so far, a cable that is switched off counted as not judged.

## NOT OK on GitHub, waiting for a new head

- #3625 @bde31c02 (a stop can be taken by a generator of the same name) and #3626 @39248490 ("evenly" puts ship classes on the same moment): one ask each. Test files and planted faults still run here.
- #3619 is read by second pass (17); my reading of f1e66a1b found nothing.

## OK given today (they stand while the head does)

#3296 bb3c3b94, #3430 a038711f, #3608 624492bf, #3613 876623d5, #3327 ac702d04, #3269 fae7f4f7, #3383 74738c12, #3614 6f2d5907 (gate file, exact head), #3618 68822175, #3623 60c4a92d, #3600 c1dc3027, #3295 290baf48, #3401 8259b633, #3601 4bc584b4, #3315 b73c9abe, #3607 62ee4318, #3602 6034c8c8, #3306 08db73d8, #3256 4c89794a. The verdicts are on the PRs.

## Findings that are not on GitHub

- **#3416 @474cfde3cea3dd51896de4636497e5febf946eef (parked), would be NOT OK:** (1) the MIP gap field saves another value than typed: 0.02 gives 0.0102, 0.005 gives 0.01005; keep the typed text until the field is left. (2) `starts_flags.reach` raises on damaged stored flags or gives nan, so the sensitivities do not start. Small: `precisionNote` lists steps of unknown precision under "move the NPV by less".
- **#3108:** `psse_status.json` claims EMT windows when the EMT pack is refused.
- **#3276 @e2faf134:** wanted a note on a relay without a NO side and on two values of `relay_sensitivity`.
- **#3556:** the figures with measured load are not recalculated here; the data needs a repository that this session may not read.
- **Test gaps, low priority:** #3385 (a pocket keeps its mark; "missed where open"), #3541 (`eh_study._stage_levers` base design; fuel shortfall while "held"), #3374 (`years_read_otherwise` with an unreadable file), #3351 ("no study pin", "later looks forgotten"), #3383 (a branch with a build year and no end of life).

## Waiting for others

- New heads of #3385 and #3404 after #3295; join passes for #3448, #3455, #3243 with #3276, #3272 on #3256.
- Task 09 (stored undo): seven points on the plan were sent to its builder (…NKQeaV). Task 83 (planned stops, restart time): nine points sent to its builder (…jYn3nW2). Its first PR is #3625.

## How the tests are run here

`pytest` with `PYTHONPATH=<worktree>/pypsa-gui/backend:<worktree>`, HiGHS 1.16.1, one file per process, two groups at once. No `tsam`, so five tests of `test_sizing_loop_runner` skip. `test_packaging_requirements.py::test_every_unguarded_third_party_import_is_pinned_for_the_build` always fails here, for a reason of this machine.

No files only this session changes; nothing of code is unpublished.
