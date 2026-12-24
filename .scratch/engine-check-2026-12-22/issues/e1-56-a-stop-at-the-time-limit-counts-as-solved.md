<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-56 A run that stops at its time limit counts as solved although loads are not served

Status: ready-for-agent (session_01G7qCunu65TwcJf3FSH2pXE, right after E1-54)
Rank: A (GK A)
Found by: GK A (74) on master 4f40cbb7, 2026-12-24; the rule in the code read by the coordinator, the runs not repeated

A user sets "Time limit (s)" in the solver settings (none by default). `_no_solution_is_a_failure` (services/solver/objective.py) takes a stop as a plan when the cost is a finite number. HiGHS also gives a finite cost for a point that breaks the bus balances.

GK A's case: three buses, 4,000 hours, wind, battery and a cheap plant to size. The right plan costs 8.88 million.

| Method | Limit | Status in the app | Cost shown | Load not served, worst hour | Wind / cheap plant |
|---|---|---|---|---|---|
| automatic | 0.4 s | ok, time_limit | 0 | 178.6 MW | 0 / 0 MW |
| automatic | 1.5 s | ok, time_limit | 1.88 million | 155.5 MW | 0 / 0 MW |
| interior point | 0.4 s | ok, time_limit | 0 | 1.4 MW | 300 / 106 MW |
| automatic | 60 s | ok, optimal | 8.88 million | 0 | 190 / 34 MW |

**Do**
1. Accept a stop only with a valid point. HiGHS says it itself: `getInfo().primal_solution_status` was 0 in every stopped case GK A read and 2 for the finished one. For other solvers, check the point's bus balances and limits.
2. A stop with a valid plan in hand (whole-number runs) stays "ok, not proven".
3. Every place that solves: whole plan, period by period, rolling windows, sizing loop, on/off windows, studies. The helper is called in solver_service.py (two places) and myopic.py only.
4. Stored plans whose record says that they stopped at a limit: a check of their own or a solve rule, agreed with GK A.

Lands before or with the shared 24-hour deadline of #3333 and #3367, which makes such stops more common.

**Tests:** the table above in every solving place; a whole-number run stopped with a valid plan; a run without a limit unchanged.
