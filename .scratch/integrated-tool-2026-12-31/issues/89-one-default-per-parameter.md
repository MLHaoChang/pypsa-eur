# One default per parameter

Status: ready-for-agent
Blocked by: -
Size: 2 PRs
Can start before the new pages: yes

Package B9 of `../plan.md`, step 2 of its order. Builder track: **Library**. Led by: planning lead. Reviewed by: GK app, GK A2, SP20.

## What

`.scratch/defaults-disagree/spec.md` is the order; checked there on master 01dbd662. A new battery holds 6 h when the assistant or quick add makes it, 4 h from the form, and probably 1 h from a file with empty cells.

PR 1: the list of parameters with more than one default and who uses which; one place that form, schema, catalogue, templates, import and assistant read; a test that fails on a second one. Where all ways agree in effect, no value moves.
PR 2: the values the owner has chosen, with the table old, new and effect. Stored projects keep theirs.

## Done when

- The same new battery by form, assistant, quick add and file has the same values. One test over the four ways and over all parameters of the list.
- The initial charge reads in % of the capacity and appears only where it counts.

## Takes in

`.scratch/defaults-disagree/spec.md`, points 1 to 3

## Not in it

Its point 4: the inputs without a screen go to task 16's list and their pages; the trade parameters not offered stay a proposal. Prices and lives (task 76).

## Decided by the owner (31 December 2026, LIBRARY-BATTERY-3)

A new battery holds 4 hours wherever it is made (assistant, quick add, form, file with empty cells); its efficiency comes from the library. Saved projects keep their values.
