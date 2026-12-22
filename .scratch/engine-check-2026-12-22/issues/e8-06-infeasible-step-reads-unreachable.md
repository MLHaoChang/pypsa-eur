<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-06 (A): the coupling loop says "unreachable" when only its own step was too tight

Status: needs-triage

**What is wrong.** After a miss the loop divides the energy cap by four or more. If that cap is infeasible it stops with "unreachable", although caps between the two were never tried and can meet the target.

**Numbers** (case `c1`). 24 hours, 100 MW load with one hour of 130 MW, 60 MW firm unit, four 15 MW candidates, target 2 h, 2000 draws.

| Cap (per 10,000) | Plan | LOLE sampled | LOLE exact |
|---|---|---|---|
| 100 | 105.7 MW | 4.04 h | 4.30 h |
| 50 | 117.9 MW | **1.33 h, meets 2 h** | **1.35 h** |
| 42 | 119.8 MW | 1.33 h | 1.35 h |
| 25 | infeasible | | |

The loop solves 100 and 25, then reports: "No cap this search could reach produced a plan that met the target". Six of eight solves are unused.

Run: copy `harness/e8_adequacy_loops.py` to `pypsa-gui/backend/tests/test_zz_e8.py`, then `E8_CASE=<case> E8_OUT=<file> python -m pytest -q tests/test_zz_e8.py`. `harness/e8_exact_lole.py` is the second route: exact enumeration of the unit states, no app code.

**Line at fault.** `coupling.run_coupling_loop`, the `kind == "infeasible"` branch: "No met iterate can exist here". That holds for tighter caps only, not for the gap between the last miss and this step.

**Who sees it.** The coupling loop's panel, the study harness gate and the energy-hub study, which read the status.

**Fix.** When a miss exists, bisect between it and the infeasible cap within the budget; say "unreachable" only when the bracket closes, else "budget_exhausted". Test: case `c1` must end met.
