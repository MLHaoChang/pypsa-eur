<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 53 The resize loops judge the goal in every stage

Status: ready-for-agent when #3317 is on master (same files)
Size: M
Blocked by: #3317
Review: GK A2, SP18
Source: plan of task 25 of the one plan, 31 December; read on master by the planning lead, nothing run

## What is wrong

The owner decided on 23 December that every stage must reach the goal (STAGE-GOAL-1, #3164). The loops that resize until the goal is met (energy cap: `coupling_loop_runner.py`, reserve margin: `margin_loop_runner.py`) still judge the average over the stages. "Met" keeps the plan. A staged plan can so be kept although one stage misses the goal. A sentence beside the result says this (`lole_verdict.LOOP_JUDGES_THE_AVERAGE`), so it is said, but the plan that stays is the wrong one.

## Wanted

1. An iterate is "met" only when every stage reaches the goal, both ends of the range, by the rule `lole_verdict` already has for stages. No second rule.
2. The worst stage drives the search and is named in the result, with its hours.
3. "Draw until decided" (#3230) goes on until every stage is decided or the draws are used up. An undecided stage gives "not confident", never "met".
4. The loops turn one setting for the whole plan. When no value reaches the goal in every stage, the loop says which stage stops it. It doesn't add a setting per stage.
5. `frontier_loop_runner.py` and `mc_loop_runner.py`: say for each whether it averages too, and correct it the same way. `sizing_loop_runner.py` refuses stages and stays so.
6. The sentence about the average goes out everywhere it stands, also in what the assistant reads. Loop results stored before read as out of date for staged projects only.

## Values that must come out

- Two stages of equal weight with 1 and 5 hours without supply a year, goal 4: today "met" at 3, then "not met", worst stage 5.
- 3 and 3.5 hours, goal 4, both ranges below 4: "met".
- One stage: the same result as today, bit for bit.

## Templates

Both loops on the staged templates before and after, with the plan each keeps and its cost. A plan that changes goes to the planning lead before the merge; the owner sees it first.

## Not in it

Lifting the sizing loop's refusal of stages (task 25 of the one plan, slice 7); the integrated design, which judges each stage by issue 39.
