# Pages: the scenario table, "also as scenario", calculate all

Status: ready-for-agent
Blocked by: the owner's yes to the new design; 14, 43 (its `Scenarios` and `Compare` parts), 105, 107, 109
Size: 3 PRs, about 800 lines each
Can start before the new pages: no: pages

Owner, 31 December 2026: quick scenarios, a tree, all calculated together, compared. Facts: `../scenarios-together.md` (master 20b89ef806). Builder track: **Start and projects (with task 43)**. Led by: page lead. Reviewed by: GK app, SP17, Design check.

## What

Built inside task 43's project pages, in its order; this file lists what the owner asked for beyond task 43's text, so that nothing is built twice.

- **PR 1, the table** as a second view of task 43's tree ("Tree" and "Table" show the same branches): rows are what differs, columns the scenarios, the base first. Add a row by searching any input; type a value or "+20 %"; fill across; copy, rename, delete with children; branch from any column. Each column's head shows its result state (none, calculating, up to date, out of date, failed). A table with many columns scrolls sideways with the base fixed.
- **PR 2, "Also as scenario"** on every input row of the shared row part (task 13): it asks for the other value or values and the names, and adds a row and columns to the table without leaving the page. In Guided it reads "Try another value".
- **PR 3, "Calculate all"** (the page's one red button when something is out of date): the one check and the one confirmation of task 107, then progress per scenario with "n at once, m waiting" and the reason from `run_slots`, stop per scenario and for all. From there "Compare" opens task 43's compare part with all finished scenarios, differences to the base, the charts and the export of task 109.

## Done when

- From an open project: three scenarios of one value in under a minute and without leaving the input page; calculated together; compared in one table.
- Guided and Expert show the same table; a read-only member sees everything and can change nothing.
- Pictures: empty table, twelve columns, calculating, one failed, compare; both modes and themes.

## Tests

As `../page-orders.md` asks; one test goes from an input row to the comparison.
