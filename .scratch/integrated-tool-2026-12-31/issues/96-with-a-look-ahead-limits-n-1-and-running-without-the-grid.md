# With a look ahead: limits, N-1 and running without the grid

Status: ready-for-agent
Blocked by: 95; the owner's answer on later years on sample weeks (`../solve-years.md`, second table)
Size: 2 PRs, about 600 lines each
Can start before the new pages: yes, after its blockers; no page

Owner, 31 December 2026: SOLVE-YEARS-2. Facts: `../solve-years.md` (master 20b89ef806). Builder track: **Several years**. Led by: planning lead. Reviewed by: GK A2, SP18, GridSpine for N-1 and the island.

## What

A solve with a look ahead holds the year being decided hour by hour, and sample weeks of every later year (`solver/myopic.py:74`). A rule must know which of its rows are exact and which are an estimate.

**PR 1:** the rules of task 95 with a look ahead. The year being decided gets its exact row. Each later year gets the same row on its weighted sample weeks, so that the plan doesn't build what a later limit forbids. The result names it beside the limit: "later years estimated on n sample weeks". Converter and STATCOM sizes over a part that spans years (`solver/pcs_statcom.py:40`) the same way.
**PR 2:** N-1 with scope "horizon" when the grid changes between years (`validation_service.py:784`): each year's sample weeks are checked with that year's grid; until then it stays refused. A stage that has nothing left to size is still solved with N-1 (`solver/solve_rules.py:72`). Running without the grid (`solver/island.py:217`): its rows go on the hours of the year being decided only; this part waits for the island on several years (`solver/island.py:185`, task 25).

## Done when

- With sample weeks that cover the whole year, the look ahead gives the result of all years together, for every rule. A test does this on the small site of task 93.
- A later year's limit that the sample weeks can't show (an extreme week left out) is caught when that year is decided; the test has such a case and the plan stays feasible or says which limit can't be met in which year.
- The matrix of task 93 has no `refuses` left in the look-ahead column except the two cases of `../solve-years.md`'s second table.

## Tests

As above; mutant: weight the sample weeks with 1.
