<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-30 The study report doesn't say that the plan's operating cost rests on partial starts

Status: needs-triage
Suggested rank: A
Found by: GK A, on master 4b07bcfc, 23 December

**What happens:** the hub study plans process units with linearised starts and stops, then checks the plan with real ones. On the shipped template `eh_ammonia_staged` that check is flagged for 2030: 4.40 m EUR operating cost with real starts and stops, against 0.91 m EUR in the plan. Both are present values for the whole period 2030 to 2034. The study report doesn't mention it.

**Parts:**
1. The report states the check's result (builder of the CI PRs; short plan first, then GK A, second pass, UX).
2. The plan itself uses real starts and stops (below).

## Part 2, measured by GK A on master 4b07bcfc

It reaches the figures a user decides on. Real-start columns use a corrected ramp rule (E1-32).

| eh_ammonia_staged | Today | Today's sizes, real starts | Sizes chosen with real starts |
|---|---|---|---|
| Plan cost, m EUR | 124.58 | 128.49 | 126.62 |
| Cost of ammonia, EUR/t | 400 | 438 | 410 |
| Investment case, NPV before tax, m EUR | 61.2 | 85.6 | 86.8 |
| Hydrogen store, MWh | 34 | 34 | 72 |
| Ammonia tank, MWh | 464 | 464 | 420 |
| New electrolysers 2030 / 2035, MW | 18.7 / 10.7 | same | 17.9 / 12.8 |
| New solar 2035, MW | 13.2 | same | 15.4 |
| Grid power 2030, MWh/yr | 2,680 | 13,337 | 7,296 |
| Ammonia bought 2035, t/yr | 10,780 | 9,930 | 9,690 |

- The extra cost is real grid power; nothing is unserved and no penalty price is involved. Today's plan runs the plant below its 40 % minimum in 47 of 168 hours in 2030.
- The NPV rises because the comparison site gets worse: it has no tanks, and in 2027 it can't run at all (minimum 2.67 t/h, delivery 2.08). Plan and comparison site always use the same method. The IRR (25 % today, 219 % and 532 %) isn't quoted before finance has looked at it.
- Only eh_concentrator_staged also has such units: plan cost +0.07 %, NPV 61.3 to 61.7 m EUR.

**Order (coordinator, by ACCURACY-FIRST-1 and RUNTIME-24H-1):**
1. E1-32, the ramp rows.
2. Real starts by default: main and comparison solves of the study, the user's own solve, the comparison site.
3. A second solve with fixed starts for the prices (8 s here).
4. Precision 0.1 % or better; the default 1 % is 1.3 m EUR here.
5. If a solve doesn't finish in time: today's method, said so, with the measured gap.

Plan first, to GK A and GK finance. An estimate for the whole study is under an hour.

**Done when:** no figure that a user decides on rests on a flagged plan without saying so; nine templates before and after.
