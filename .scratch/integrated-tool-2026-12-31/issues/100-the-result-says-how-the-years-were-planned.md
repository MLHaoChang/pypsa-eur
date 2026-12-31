# The result says how the years were planned, and no figure is missing

Status: ready-for-agent
Blocked by: 93; #3560, #3231 (cost files); the report part after task 38
Size: 1 PR, about 500 lines
Can start before the new pages: engine part yes; the place on the result page waits for task 53

Owner, 31 December 2026: SOLVE-YEARS-1, SOLVE-YEARS-2. Facts: `../solve-years.md` (master 20b89ef806). Builder track: **Money**. Led by: planning lead. Reviewed by: Finance, GK A2, SP18.

## What

Three figures are missing or partial after a stage-by-stage plan:

- `adequacy/solve_basis.py:118`: the study's cost is "none" (the plan's own total is the last stage's alone, `results/objective_decomposition.py:235`).
- `adequacy/eh_report.py:456`: the cost of energy is left out.
- `routers/simulation.py:1634`: the total is named "system cost" without the year it is discounted to.

`cost_totals.py` already computes one total that is the same for all three ways. The three places read it. The result record (`../plan.md`, shape "Result") gets two fields: the way, and for a look ahead the number of sample weeks.

## Done when

- On a site where the stages don't interact, the three ways show the same total, cost of energy and study cost to the cent.
- Result, report and workbook name the way in one line ("Years planned stage by stage, with a look ahead of 8 sample weeks").
- A stored result from before this task reads "way not recorded", never a guess.

## Tests

The equality above; mutant: sum the stages' own totals (counts kept units twice).
