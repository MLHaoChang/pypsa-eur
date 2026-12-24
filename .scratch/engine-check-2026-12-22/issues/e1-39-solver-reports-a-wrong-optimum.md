<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-39 The solver can report a wrong optimum for an on/off plan

Status: ready-for-agent
Rank: A
Found by: GK A (74), reviewing #3259; seen once in 105 random plants of several modules, in none of 276 single units

HiGHS 1.14.0 reports 1,000 as optimal, at a gap of 0, where a plan at 970 fits every row. With `presolve` off it finds 970. Case: 2 modules (minimum 40 %, ramp 20 %, start limit 60 %, start cost 30), load 4 / 10 / 10 / 16 / 0 / 18; the full case is in the review comment on #3259 of 2026-12-23 18:43Z.

It touches every result that says how close it is to the best plan.

**Do, in this order:**

1. Reproduce it on the plain model file, without our code, and rule out tolerances: check the 970 plan with exact arithmetic against the rows.
2. Find the smallest cause: which presolve rule, and whether newer and older HiGHS versions are right.
3. Measure how often it happens: random on/off plants and all templates with on/off units, `presolve` on against off, and against a second solver where one is installed.
4. Measure the time `presolve` off costs on those templates (up to 24 h per run is accepted; accuracy goes first).
5. Propose the remedy: a version, a single rule switched off, or `presolve` off for on/off solves; plus a check that catches a wrong optimum later.

**Done when:** the case returns 970, the random comparison finds no difference, and the result page never claims a gap the solver got wrong.

A report to the HiGHS project is something sent outside: the owner decides that.

## Another reason for the new pin (24 December)

HiGHS 1.14.0 and 1.15.1 end the whole process (segmentation fault in the presolve rule "Aggregator") on 1 of 300 random ammonia sites with on/off units, every time; 1.16.1 solves it. Seen by the builder of the ammonia site's real starts. Since #3311 the app leaves presolve out for such plans, so it should not reach this rule. The second PR (pin 1.16.1) takes that plan as a test case.
