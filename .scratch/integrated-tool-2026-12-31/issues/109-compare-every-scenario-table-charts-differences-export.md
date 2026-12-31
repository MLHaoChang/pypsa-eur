# Compare every scenario: table, charts, differences to the base, export

Status: ready-for-agent
Blocked by: 12 (shape: one result record); the server part beside the 25 open PRs in `routers/compare.py`: new files only until they land
Size: 2 PRs, about 700 lines each
Can start before the new pages: server yes, after 12; the page is task 43's Compare

Owner, 31 December 2026: quick scenarios, a tree, all calculated together, compared. Facts: `../scenarios-together.md` (master 20b89ef806). Builder track: **Scenarios**. Led by: planning lead; page part: page lead. Reviewed by: GK app, SP17, Finance for the money rows, Security (export).

## What

Extends task 37 ("compare more than two") and feeds task 43's `Compare` part; it doesn't build a second page.

**PR 1, new `services/compare/many.py`:** reads the result records (task 12) of any number of scenarios or projects and gives one table: rows are the figures (verdict, hours without supply, cost by kind, sizes per unit and year, energy by source, CO2, loadings, each grid check), columns the scenarios, each cell with its difference to the base as amount and percent. A scenario without a result or with one out of date gives no difference and says why; scenarios calculated with different hours or a different way of planning the years (task 100) are marked "not comparable in cost". Rows that are the same everywhere can be folded away ("only what differs"). Sorting and ranking by any row.
**PR 2:** chart data from the same table (bars per scenario for one figure, sizes per scenario, cost against hours without supply as points, a tornado for scenarios that change one row each); export of the table with the scenario table of task 105 beside it as workbook and CSV, through the existing report path. Today's two-project routes stay until task 43 replaces their page, then go in that PR.

## Done when

- Twenty scenarios in under two seconds from stored records; nothing is solved or loaded as a network for it.
- Every figure equals the one on that scenario's own result page (one source: the record).
- The export opens with the base in the first column and the differences as numbers, not text.

## Tests

Three scenarios with known differences; one out of date; one with other hours; mutant: difference against the neighbour instead of the base.

**From Finance's reading of PR 1 (31 Dec):** the PR that fills the table sets `investment_case` on net present value, rate of return, levelised cost and payback; otherwise cases of different length compare without a warning. One test per figure.
