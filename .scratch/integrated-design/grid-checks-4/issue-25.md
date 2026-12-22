<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Issue 25, first part: the outage check of a normally open connection

Status: built, not yet reviewed. Stacked on `claude/one-connection-checks` (issue 24, PR 1).

GK GridSpine (10) gave a GO on 22 December 2026 with these conditions:

1. An hour whose load flow with the connection closed has no solution is not judged, not a fail: `not_converged` stays empty, a sentence goes into `notes`.
2. Without any case the reason is still written; verdict "not_evaluated", and the row shows the reason.
3. `_planning_counts`: `not_judged_reason` is text, `not_judged` equals `cases` (0 included), no fail, `not_converged` empty, the verdict follows from the counts. Anything else is unreadable.
4. The cases are listed, the screen is not called, there are no result columns.
5. Off the grid the row does not say that the campus's own N-1 is screened. UX has the words (built: "Off-grid, the TSO's grid code does not apply.").
6. Old runs are recognised from the run's own `campus.yaml` and a missing `not_judged_reason`; an unreadable file reads unknown too.
7. Every other reader of the summary and the table is listed in the PR body; none shows an old pass or fail.

Only `pcc.tie_normally_open` decides; a closed connection stays byte-identical.

GK GridSpine (11) confirmed the GO and the conditions. UX (68) gave the words of the row, both built: "Not judged: the connection to the grid is normally open, and the outage check does not run on the island load flow yet.", and no sentence about the TSO's grid code beside it. Tell the gatekeeper; if it wants the point kept, UX's form is: "While the site runs off the grid, the grid operator's outage rules do not apply."

## State, 22 December 2026

- Nine templates before and after: only the two microgrids change, eh_microgrid from 4 fails of 18 to 0 of 18 and eh_microgrid_staged from 12 of 84 to 0 of 84, all not judged. The other seven were studied without an error; their figures still have to be compared with the "before" by the next session. `nine_sites.py` must read the table with `reindex(columns=...)`, because the unjudged table has no `load_lost_mw`.
- Passed on the last code: `test_open_connection_planning.py` (7), `test_grid_readiness_off_grid.py` (23), 23 selected tests of `test_grid_readiness_gc03.py`.
- Passed before the last wording change: `test_one_connection.py` (52), `test_campus_planning_strength.py` (61), all of `test_grid_readiness_gc03.py` (102), `test_campus_planning_strength_stage.py` (14), `test_control_strategy_service.py` (97).
- Mutants before the last change: `campus_study.py` 9 killed, 1 survived (`if not emergency`, only indented here; `test_campus_planning_strength.py` counts that note). `grid_readiness.py` had three survivors: two in a function that is now gone, and `un and not tie`, for which the test without a case was made stricter. `campus_electrical_service.py` had no result yet. Run the two service modules again.

Left:

1. `prepush.sh`, `mp-code-review`, and the mutants of the two service modules on the last code. The wider tests passed: `test_campus_electrical_service.py` (136), `test_campus_contingency_list.py` (50), `test_grid_readiness.py` (201), `test_campus_grid_code_service.py` (169). They ran while the last wording change was made, so CI has to confirm them. One mutant that survived in `_planning_counts` is equivalent: without `failures` in the check of an open connection, `not_judged` == `cases` beside a fail still disagrees with the table's rows.
2. The PR, stacked on `claude/one-connection-checks`, with the readers of the summary and the table: `grid_readiness._planning_judged`, `get_state` (`_planning_results`), which the campus endpoint and the chat tool serve; no page, report or workbook reads it by name (searched, not proven). Then GK GridSpine (11), UX (68) and the second pass (18).

Follow-up to check: `solve_cases` also runs the transformer outages of the sizing with the grid connected on such a site. Does that decide the rating of a transformer that is not at the connection point?
