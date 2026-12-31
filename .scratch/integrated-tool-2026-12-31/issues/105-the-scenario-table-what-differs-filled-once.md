# The scenario table: what differs, filled once

Status: ready-for-agent
Blocked by: PR 1: -. PR 2: 11 (shape: branch) and 37
Size: 2 PRs: about 600 (new files) and about 600
Can start before the new pages: PR 1 yes, now; no page

Owner, 31 December 2026: quick scenarios, a tree, all calculated together, compared. Facts: `../scenarios-together.md` (master 20b89ef806). Builder track: **Scenarios**. Led by: planning lead. Reviewed by: GK app, SP17, Security (PR 2 writes projects).

## What

Extends tasks 11 and 37: they store a branch as its differences. This task is the table over those differences. Rows are the values that differ, columns the scenarios; the base is the first column.

**PR 1, new package `services/scenario_table/` (no route, no store):**
- A cell is "same as parent", a value, or a change in percent or by an amount of the parent's value. A column names its parent, so a branch of a branch is a column whose parent is another column: the tree and the table are two views of one thing.
- A row is any input of the list the calculation reads (`integrated_design/inputs.py`, the attribute catalogue), for one unit, a kind of unit or the whole site; for a series: scale, shift, or another series by name.
- Functions: add row, add column, copy, rename, delete with children, fill a row across columns ("-20 %, base, +20 %"), all combinations of two rows, and "what does this column change against the base" in words.
- It checks without the engine: unknown input, value out of its range, a change of a value the parent doesn't have, a loop in the tree.
- The four values of today's bundle (`study_chain/bundle.py:73`) and the three stress members are four rows and three columns of this table; a test turns a stored bundle into a table and back.

**PR 2, on the Branch shape:** reads and writes the table as branches (task 11's store, nothing new beside it); routes for the page and the assistant; a changed base cell marks every column that reads it out of date (task 37's rule); the limit of three and the tie to the data centre go (`bundle.py:66`, `:4`), with "Three futures" as a ready-made table for every template. A template can bring a table (task 37's last point).

## Done when

- Twenty scenarios of any template from one table, each differing in any input, with no copy of the unchanged data.
- A column and the same change made by hand in a branch give the same fingerprint and the same result.
- Old bundles open as tables.

## Tests

Round trip table to branches to table; percent of a parent that itself is a percent of the base; mutant: apply a percent twice.

## Not in it

Running (tasks 106, 107). The page (task 110).
