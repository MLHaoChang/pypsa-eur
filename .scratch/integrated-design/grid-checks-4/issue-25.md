<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Issue 25, first part: the outage check of a normally open connection

Status: ready-for-agent

Built on `claude/open-connection-outage-check`, stacked on `claude/one-connection-checks` (issue 24, PR 1).

## Comments

GK GridSpine (10) gave a GO on 22 December 2026 with these conditions:

1. An hour whose load flow with the connection closed has no solution is not judged, not a fail: `not_converged` stays empty, a sentence goes into `notes`.
2. Without any case the reason is still written; verdict "not_evaluated", and the row shows the reason.
3. `_planning_counts`: `not_judged_reason` is text, `not_judged` equals `cases` (0 included), no fail, `not_converged` empty, the verdict follows from the counts. Anything else is unreadable.
4. The cases are listed, the screen is not called, there are no result columns.
5. Off the grid the row does not say that the campus's own N-1 is screened. UX has the words: no such sentence at all, see below.
6. Old runs are recognised from the run's own `campus.yaml` and a missing `not_judged_reason`; an unreadable file reads unknown too.
7. Every other reader of the summary and the table is listed in the PR body; none shows an old pass or fail.

Only `pcc.tie_normally_open` decides; a closed connection stays byte-identical.

GK GridSpine (11) confirmed the GO and the conditions. UX (68) gave the words of the row, both built: "Not judged: the connection to the grid is normally open, and the outage check does not run on the island load flow yet.", and no sentence about the TSO's grid code beside it. Tell the gatekeeper; if it wants the point kept, UX's form is: "While the site runs off the grid, the grid operator's outage rules do not apply."

## State, 22 December 2026

- Nine templates before and after: only the two microgrids change, eh_microgrid from 4 fails of 18 to 0 of 18 and eh_microgrid_staged from 12 of 84 to 0 of 84, all not judged. The other seven were studied without an error; their fail counts are the same as before, except the hybrid plant (see below). `nine_sites.py` must read the table with `reindex(columns=...)`, because the unjudged table has no `load_lost_mw`.
- Passed on the last code: `test_open_connection_planning.py` (7), `test_grid_readiness_off_grid.py` (23), 23 selected tests of `test_grid_readiness_gc03.py`.
- Passed before the last wording change: `test_one_connection.py` (52), `test_campus_planning_strength.py` (61), all of `test_grid_readiness_gc03.py` (102), `test_campus_planning_strength_stage.py` (14), `test_control_strategy_service.py` (97).
- `mp-code-review` is done on both axes. Fixed: the off-grid sentence for a run whose check failed or that has no check; an empty campus file or a flag that is not true or false reads unknown; a blank reason counts as none; three comments. Kept: `open_tie` is read in four places of `planning_campus`, so that the closed path stays as it was; `get_state` serves a reason beside a fail as recorded, since the study never writes one (the readiness row refuses it).
- The hybrid plant's 3 fails of 10 are the same on issue 24's branch. Neither microgrid has a transformer that is sized, so the follow-up below concerns no template.

- `prepush.sh` passed on the reviewed code (two mapped backend steps cut off at 300 s without a failure; CI covers them). After the last merge of `claude/one-connection-checks` the closest files were run again.
- Mutants of `campus_study.py`: 9 of 10 stopped; the survivor only indents an existing line. Service modules: 61 of 65 in `grid_readiness.py` and 17 of 18 in `campus_electrical_service.py`; four of the five survivors now fail a test added afterwards. The last one, in `_planning_counts`, is equivalent: without `failures` in the check of an open connection, `not_judged` == `cases` beside a fail still disagrees with the table's rows.

Left: the reviews of the PR (GK GridSpine (12), UX (68), then the second pass (18)).

## Follow-up: transformer sizing on an open connection (answered from the code, no template shows it)

Yes, it can decide a rating. `campus_flow.held_groups` leaves out only the groups at the connection point. Every other group of two or more transformers on such a site is still sized by `size_transformers` from `solve_cases`, whose N-1 cases keep the grid connected and holding the balance at the connection point. No template has such a group: the sizing table of both microgrids is empty. A site that has one gets `adequate` and `recommended_unit_mva` from a state it does not run in. To decide by the gatekeeper: mark such a group "not judged" too, or wait for the island load flow (issue 25, second part).
