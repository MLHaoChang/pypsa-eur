<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-04 — A run that happens to see no shortfall is certified, with a 95 % range of 0 to 0

Status: needs-triage; partly done (#3136), checked 2026-12-30; left: Sampling can still report no shortfall when it takes two rare outages together; only single rare units are covered.
Rank: A
Area: E4, Monte Carlo verdict

**What is wrong.** When no draw contains a shortfall, the spread is zero, so the "95 % range" is printed as 0 to 0 h, the run stops as converged, and the study certifies any goal above the smallest step. Seeing nothing in 500 draws does not show that: on a representative week one event weighs 52 times, so rare outages are often not drawn at all.

**Reproduction.** `.scratch/engine-check-2026-12-22/repro/e4/e4_01_to_04.py`, part 4. One week, weight 52.14, repair 50 h, 500 draws, 150 seeds.

| Fleet | True LOLE (closed form) | Goal | Certified |
|---|---|---|---|
| 1 of 2, q 1.85 % | 3.00 h/yr | 2 h/yr | 32 % of runs |
| 2 of 3, q 1.07 % | 2.99 h/yr | 0.5 h/yr | 29 % of runs |

Second route, by hand for the first row: both units down at hour 0 has probability 3.4e-4 and starts at 1.4e-5 per hour after, so a draw has an event with probability 2.6e-3 and 500 draws see none with probability 0.9974^500 = 27 %. The engine saw none in 29 % of the seeds. A true 95 % range would miss the true value in about 5 % of runs.

**Who sees it.** The study's verdict ("Certified: no shortfall expected"), the Monte Carlo panel, the loops and readiness: `certification_verdict` compares the upper end, 0 h, with the goal; `lole_verdict` calls it confident for the same reason, before it reaches its "one more event" test.

**Not the known rules.** adequacy-loops 04 covers an estimate that saw at least one event. DRAW-FLOOR-1 and `below_floor` compare the goal with one hour of one draw (0.10 h/yr here), not with what a whole outage weighs. DC COH 29b already fixed this case for critical feeders only, with the closed form.

**Lines at fault.** `services/adequacy/mc.py` `_mean_ci` and `_cov` (0/0 counts as converged); `eh_study.py` `certification_verdict`; `lole_verdict.py` `lole_verdict`.

**Fix.** Owner's choice, see the area report. In every option the range is never 0 to 0 and the run draws on to the limit before it may say "converged".

**Test.** The table above: certified in at most 5 % of 300 seeds.
