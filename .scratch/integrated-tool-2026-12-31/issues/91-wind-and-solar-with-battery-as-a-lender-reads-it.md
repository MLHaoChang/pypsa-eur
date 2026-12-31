# Wind and solar with battery, as a lender reads it

Status: ready-for-agent
Blocked by: 25; #3231
Size: 3 PRs
Can start before the new pages: no, after 25; the plan can be written now

Package B7 of `../plan.md`, step 5 of its order. Builder track: **Money**. Led by: planning lead. Reviewed by: Finance, GK A2, SP18.

## What

Checked on master 01dbd662: the battery may charge from the grid through an import "for auxiliaries" for which no load exists (`eh_ipp.py:456`). A limit on battery cycles exists as a field of the battery form (`models/flex_archetypes.py:370`) and nothing reads it. No yield of a poor year (P90) exists.

PR 1: a switch "may charge from the grid"; a limit on cycles a year that the plan keeps, for every battery of every template; the plant's own use as a load.
PR 2: yearly yield as a middle and a poor year (P50, P90) with the spread's source; debt sized on the poor year.
PR 3: availability of turbines, solar and battery as a range that lowers the yield, never counted together with the failures of the reliability run.

## Done when

- With the switch off, no hour charges more than the plant makes.
- 6,000 cycles in 20 years: at most 300 a year in the plan.
- Debt on P90 with a cover of 1.3 by hand.

## Takes in

"No grid charging, cycle cap", "P90 yield", "unit availability", "Import limit for auxiliaries" of the template review

## Not in it

Reserve markets (E23, task 48). Wording of wear cost and contracts (task 57).
