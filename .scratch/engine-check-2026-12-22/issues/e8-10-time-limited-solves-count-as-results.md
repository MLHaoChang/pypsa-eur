<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-10 (A): a solve stopped by the time limit is shown as a finished point, at 0 EUR

Status: needs-triage

**What is wrong.** The frontier study, the coupling loop and the margin loop accept every solve whose status is "ok". HiGHS also returns "ok" when the time limit stops it, so an unfinished LP becomes a point or a round like any other.

**Numbers** (case `t2`, network of E8-06 with six candidates, "Time limit (s)" on the solver settings set so low that no solve finishes):

| Cap (per 10,000) | Shown | Without the limit |
|---|---|---|
| 100 | ok, 0 EUR, 0 MWh shed | 1,174,535 EUR, 24.3 MWh |
| 50 | ok, 0 EUR, 0 MWh shed | 1,424,218 EUR, 12.15 MWh |

The study ends "done" with no warning. In case `t1` the coupling loop samples these empty plans, finds LOLE 24 of 24 h and reports "unreachable" for a target of 5 h; the network meets 5 h at a cap of 100 (LOLE 4.04 h).

The limit used is extreme to make the case small. A real limit stops a large LP in the same way. A binary unit commitment stopped with a feasible plan is accepted by the same line (read, not run); without one it is reported as failed.

Run: copy `harness/e8_adequacy_loops.py` to `pypsa-gui/backend/tests/test_zz_e8.py`, then `E8_CASE=t2 E8_OUT=<file> python -m pytest -q tests/test_zz_e8.py`.

**Line at fault.** `status not in ("ok", "optimal")` in `frontier.run_frontier_sweep`, `coupling._iterate`, `coupling_loop_runner.solve_at` and `margin_loop_runner.solve_at`. `front._solve_point` reads the condition instead and is right.

**Fix.** Judge on the condition in all four, as `front` does. A unit-commitment plan stopped with a known gap may stay, with the gap named, as the sizing loop does. Test: case `t2` gives points without numbers and the word "time_limit".
