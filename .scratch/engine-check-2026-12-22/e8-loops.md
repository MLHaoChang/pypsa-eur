<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8: the loops

Every number here was recomputed outside the loop it checks. Findings: `issues/e8-*.md`.

## 1. Sizing loop

| Item | What the code does |
|---|---|
| Start | Design-intent comparison (`routers/compare.py`), chain feedback (`study_chain/feedback_template.py`) |
| Each round | Solves a fresh copy of the project under all cuts so far; reads the forward checks of that solve; tightens cuts |
| Changes | Cuts table (import cap, Pst, PQ margin, smoothing, grid-forming MVA, battery floors); transformer frozen after round 2 |
| Stop | All checks pass; cost moved < 0.5 % and sizes < 2 % with a check failing (not converged); no tighter cut (not converged); no lever (unresolved) |
| Limit | 5 rounds, then one full-year solve when the rounds used a reduced year |
| State | In memory; nothing is written to the project |
| Ends shown | converged, not converged, unresolved, failed, aborted |

Checked:

- **Last round used.** Each round starts from `base.copy()` with the merged cuts; the pq margin grows by the measured shortfall only, floors are absolute, so nothing is added twice.
- **The end is the truth.** Sizes, checks and verdict come from the final solve. The cost does not: E8-01, E8-02, E8-03.
- **Right answer.** Brute force over four transformer sizes at two transformer costs: E8-05.
- **Stops.** Controller read end to end; only an empty failing list on an optimal solve gives "converged".
