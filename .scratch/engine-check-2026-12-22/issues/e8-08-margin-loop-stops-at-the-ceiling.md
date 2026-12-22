<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-08 (A): the margin loop returns the largest possible margin and never looks below it

Status: needs-triage

**What is wrong.** From the first miss the loop jumps to at least a 300 % margin, which is cut back to the fleet's ceiling. If the ceiling meets the target it stops there, because the midpoint also lies above the ceiling. The answer is then the dearest plan the fleet allows.

**Numbers** (case `m2`). Three 60 MW units, six 15 MW candidates, 130 MW peak, ceiling 99.6 %, target 0.05 h, 2000 draws, 8 solves allowed:

| Margin | Cost, EUR | LOLE sampled | LOLE exact |
|---|---|---|---|
| 35.5 % (first round) | 72,533 | 0.159 h | 0.158 h |
| 60 % | 746,003 | 0.0685 h | 0.0625 h |
| **65 %** | **884,214** | **0.0105 h, meets** | **0.0112 h** |
| 99.6 % (the loop's answer) | 1,848,780 | 0.0005 h | 0.0002 h |

The loop used 2 of 8 solves and its answer costs 2.1 times a plan that also meets the target. The same with seed 6 and with 3 solves allowed. "The target is met" is true; "cheapest margin verified" hides that nothing between was tried.

It happens whenever the ceiling is below 2 x (1 + first margin) - 1, so always for a ceiling under 100 %: any project whose candidates have a size limit of that order.

Run: copy `harness/e8_adequacy_loops.py` to `pypsa-gui/backend/tests/test_zz_e8.py`, then `E8_CASE=<case> E8_OUT=<file> python -m pytest -q tests/test_zz_e8.py`. `harness/e8_exact_lole.py` is the second route: exact enumeration of the unit states, no app code.

**Line at fault.** `coupling.run_coupling_loop`, the refinement's `_would_re_solve(mid, met_eps)` break. It was added to save a wasted solve; without it the plan-hash check stops at the same place.

**Fix.** When the met point was clamped, set `met_eps` to the coordinate really solved (the ceiling), then bisect. Test: case `m2` must end at or below 65 % plus the bracket left by the budget.
