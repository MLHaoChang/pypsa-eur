# WndJ6jns: second pass (18), engine and grid

Session `session_01G7qCuo2Nt1LAKgWndJ6jns`. Reads PRs independently of the gatekeepers, runs tests, plants faults. Pushes no code; verdicts are PR comments that start with `SECOND PASS OK @<sha>` or `SECOND PASS NOT OK @<sha>` and end with `Reviewer: WndJ6jns`. State: 31 December 2026, 11:15Z.

## Read, OK when the last planted faults are through (no verdict on GitHub yet)

| PR | Head | What was read | Still open here |
|---|---|---|---|
| #3665 | f5c318a4586f5755dde7bea9eeac76db69c206e7 | commits after 9af8bb10 (stored undo of a taken design); tests pass; an edit of `control` through the app counts as a change | 13 planted faults |
| #3628 | 85417b32717dbf5ac2965e54b14199a59cb8822e | whole; tests and page tests pass | last of 14 planted faults |
| #3653 | c7c92ded9490e67643e80799544be4d202b9e38d | whole; own search over every start hour gives the same verdict in 28 cases | 3 planted faults |

## NOT OK on GitHub, waiting for a new head

- #3430 @6cfbb3c5; Codex: #3659 @ed2f9275, #3660 @746604e9, #3662 @86221b6e. The asks are on the PRs.

## OK given (they stand while the head does)

All verdicts are on the PRs; the newest are #3655 70618d9f, #3272 667624dd, #3600 2a32f2e6, #3656 82082a04, #3314 a2b5055d, #3328 4c60dc85, #3331 d4ade06c, #3408 d7537fab (conflicts with master; the joined head needs a look at the join only).

## Findings that are not on GitHub

- **#3416 @474cfde3cea3dd51896de4636497e5febf946eef (parked), would be NOT OK:** (1) the MIP gap field saves another value than typed: 0.02 gives 0.0102, 0.005 gives 0.01005; keep the typed text until the field is left. (2) `starts_flags.reach` raises on damaged stored flags or gives nan, so the sensitivities do not start. Small: `precisionNote` lists steps of unknown precision under "move the NPV by less".
- **#3108:** `psse_status.json` claims EMT windows when the EMT pack is refused.
- **#3276 @e2faf134:** wanted a note on a relay without a NO side and on two values of `relay_sensitivity`.
- **#3556:** the figures with measured load are not recalculated here; the data needs a repository that this session may not read.
- **Test gaps, low priority:** #3385 (a pocket keeps its mark; "missed where open"), #3541 (`eh_study._stage_levers` base design; fuel shortfall while "held"), #3374 (`years_read_otherwise` with an unreadable file), #3351 ("no study pin", "later looks forgotten"), #3383 (a branch with a build year and no end of life).

## Waiting for others

- Join passes for #3448, #3455, #3243 with #3276, #3408; #3626 with one Security commit.

## How the tests are run here

`pytest` with `PYTHONPATH=<worktree>/pypsa-gui/backend:<worktree>`, HiGHS 1.16.1, one file per process, two groups at once. No `tsam`, so five tests of `test_sizing_loop_runner` skip. `test_packaging_requirements.py::test_every_unguarded_third_party_import_is_pinned_for_the_build` always fails here, for a reason of this machine.

No files only this session changes; nothing of code is unpublished.
