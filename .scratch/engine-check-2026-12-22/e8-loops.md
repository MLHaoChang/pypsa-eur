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

## 2. Margin loop and Monte Carlo loop

| Item | Margin loop | Monte Carlo study |
|---|---|---|
| Start | `POST /results/margin_loop` | `POST /results/mc` |
| Each round | One capacity expansion at a reserve margin, then a sampled LOLE of that plan | A batch of draws |
| Stop | Target met, then bisection between miss and met; ceiling missed; budget | Coefficient of variation of LOLE at or below 5 %, or the draw limit |
| Limit | 8 solves plus one probe | `MAX_DRAWS` |
| State | A private copy; the project changes only with "apply final", withheld after an edit | One snapshot; writes nothing to the network |
| Ends shown | met, not confident, budget exhausted, unreachable, aborted, failed | done, aborted, failed; the result carries `converged` |

Checked:

- **Right answer.** Against a sweep of 11 margins and an exact enumeration of unit states: E8-08, E8-09.
- **Sampling.** LOLE within 0.3 h of exact at 4.3 h and within 0.01 h at 0.16 h and below, 2000 draws. Two seeds give the same margin.
- **Stops.** Target 0.0008 h, too fine for the draws: "not confident", as it should. Ceiling missed: named.
- **ELCC bisection.** By reading: every probe reuses the baseline's draws, a stop mid-way returns "aborted" with no credit.
