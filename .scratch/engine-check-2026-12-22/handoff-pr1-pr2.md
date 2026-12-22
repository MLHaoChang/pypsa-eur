<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: sizing loop PR 1 (E8-01 to E8-04) and PR 2 (E8-11, E8-12)

Delete this file, `pr1-body-draft.md` and `pr1-affected-tests-partial.txt` before PR 2 opens. They are only on PR 2's branch.

Reviewers: GK A2 (10) session_01G7qCuiTQdyXcnwu6zvHd6u; second pass (13) session_01G7qCuke7dA6VAMsKM68PT5; UX (64) and Security (14) as in the brief.

## PR 1: branch `claude/sizing-loop-transformer-cost` @213294de, unchanged this session, no PR, no OKs

- Affected tests, four jobs: `pr1-affected-tests-partial.txt` lists the files done, all passed. About one file a minute on this machine, with mutants beside them. The run dies with the session.
- Mutants: `intent_table.py` 9, 6 killed; the 3 survivors drop an `or []` / `or {}` fallback. `sizing_loop.py`: 17 of 24 seen this session, 16 killed, 1 survivor (`<` to `<=` beside a 1e-9 tolerance); the two on the final row (line 333) are not re-run yet.
- Not run: `sizing_loop_runner.py`, `energization.py` (their test file takes over 4 minutes a run: use a temporary, uncommitted test module that imports only the tests PR 1 added), `chosen_sheet.py`, `campus_electrical_service.py`, `routers/compare.py`.
- Run mutants in a separate worktree: they edit the source, and the stop hook then asks to commit it. Never commit that.
- Left: rest of the affected tests, `--shuffle`, `prepush.sh`, `@@TESTED@@` and the session id in the body draft, open the PR, ask for reviews (Security for C7). Tell UX: `reduce` is not a field on the form, so the "turn on ..." sentence is left out.

## PR 2: branch `claude/schedule-limits-extendable-link`, stacked on PR 1, with #3080's head 7ac3a340 merged in; no PR

Rulings and results are in the Comments of issues E8-11 and E8-12. E8-11 is built and tested. Release note written.

The last commit is WIP and **untested**, written after the rulings:
- `rbd._PeriodView`: the flat axis takes the schedule too (key "all").
- `load_shape.import_limit` and `at_import_limit`, shared with `harness/site_import_calculations.py`; the basis sentence names the limit that holds.
- `energization.add_schedule_duals`: the shadow price goes on the link alone. Its steps' outputs are summed onto it afterwards, so it was counted once per step as well.

Left:
1. Tests for those three (figures in the rulings; the dual of a link with steps equals a fixed link's), then the existing tests of rbd, load shape, site import and energization.
2. `plausibility._links`: not started. A step's flow is already summed onto the parent's `p0`, so parent and steps are held together by comparing that. The rule skips an extendable link on a staged project, so the schedule needs its own check there. Idea for an edited schedule: the route already refuses when `solve_freshness` says inputs changed (the schedule is in the fingerprint); pass `evaluate` whether they are known unchanged, and report "not evaluated" when they are not known.
3. File the two issues named in the rulings; add the changed import-limit flags and RBD figures to the release note.
4. All affected tests, mutants, mp-code-review, prepush, PR body with the list of readers. Opens after PR 1 is on master, merges after #3080.

## PR 3

LOOP-SIZE-DOWN-1, plan in the Comments of issue E8-05.
