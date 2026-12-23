<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-10: texts and shots agreed with UX (67), 2026-12-22

1. Failure card "Solver iteration limit reached": "The solver stopped at the configured iteration limit before finishing, so there is no result. Raise or remove the iteration limit in the solver settings and re-run."
2. Failure card "Solver stopped at a limit": "The solver stopped at one of its configured limits (such as nodes, solutions or memory) before finishing, so there is no result. Raise or remove that limit in the solver settings and re-run."
3. Cost curve row, stopped: "no result: the solve hit the time limit"; "no result: the solve stopped at a solver limit, and the cheapest plan may cost up to 31 % less than the one it had found" (second half only with a gap below 100 %, also after "hit the time limit").
4. Cost curve row, not proven: "no result: the solver found no plan, and did not prove that none exists".
5. Under the cost curve: "1 target has no result. That says nothing about whether a plan can meet it." / "2 targets have no result. That says nothing about whether a plan can meet them." Only for a limit, then: "Raise or remove the limit in the solver settings and run the cost curve again."
   Above the rows, while a target has no result and no knee was found (UX (68)): "No economic knee among the targets with a result. The targets without a result may hide one."
6. Loop row: "no result: hit the time limit".
7. Loop verdict, nothing solved: "No solve in this search gave a plan to check (3 of 3 did not finish), so nothing here says whether the target can be met. The first one that did not finish hit the time limit. Raise or remove that limit in the solver settings and run the study again; a larger solve budget does not help." Another cause: "... ended with: <cause>. Fix that first and run the study again; ..."
8. Loop verdict, stopped early: "The search stopped after 3 of 8 solves without an answer, because 1 of them did not finish, so ..." and then as 7.
9. Plan vs operation: "A solver limit stopped 2 of 12 windows at a plan that is not proven the cheapest. Part of the gap may come from that." The second sentence shows only with a gap: when the full-horizon dispatch stopped too, the card says below that there is no gap (found while taking the shots).
10. Sizing loop: "Failed: round 1 hit the time limit before it finished, so it has no result. Raise or remove the time limit in the solver settings and run the sizing loop again."

Shots with the PR, crops of at most 800 px: the failure card for the iteration limit; the cost curve with a stopped, an unproven and a proven row; one loop with verdict 7; the sizing loop's verdict; the plan vs operation card. One dark, and Guided where the block shows there.

## Shots (`shots/`)

- `failure-*`, `windows-expert-light`: a real run in the app, stopped by a solver option.
- `loop-*`: the stored answer of a real loop with a 1 microsecond time limit.
- `windows-gap-*`: a real gap; only the count of stopped windows is filled in.
- `frontier-*`: two real points; the statuses of the last three rows are filled in.
- `sizing-expert-light`: the verdict text of the test, in a filled-in comparison row.
- Guided is shown for every block but the sizing comparison, whose words are the same there.
