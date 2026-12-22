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

From the review of #3107 (GK GridSpine 11), owed in this PR once #3107 is in the base: a test on a table the study itself wrote (the `ran` fixture of `test_control_strategy_rerun.py` without its second transformer: 496 MVA intact, "ready", ESCR 15.69), and `handoff.md` without "Left to do for issue 23".

Left: wider tests, mutants on `campus_study.py`, `grid_readiness.py` and `campus_electrical_service.py`, the nine templates before and after, `prepush.sh`, the UX words, the review by GK GridSpine (11).

Follow-up to check: `solve_cases` also runs the transformer outages of the sizing with the grid connected on such a site. Does that decide the rating of a transformer that is not at the connection point?
