# Measure the three ways on every site in stages

Status: ready-for-agent
Blocked by: the harness of task 85's PR 1 (same machine, same table); can be written beside it now
Size: 1 PR, about 300 lines (script and table), no product code
Can start before the new pages: yes

Owner, 31 December 2026: SOLVE-YEARS-1. Facts: `../solve-years.md` (master 20b89ef806). Builder track: **Full year (with task 85)**. Led by: planning lead. Reviewed by: GK A2, SP18, Finance for the table.

## What

Nobody can choose well without knowing what a way costs and what it changes. Per template that has stages, and for "the long case" of `../plan.md`: run time, memory, total cost, sizes per year and missed load for each of the three ways; for the look ahead with 4, 8 and 12 sample weeks. On a week and on the full year (task 85 measures the full year anyway: one run of the machine, one table).

## Files

New: a script beside task 85's measurement script, and `../research/three-ways-measured.md`.

## Done when

- The table is with the coordinator. It answers: which way is the default, when the page recommends another one ("all years together would take about n hours"), and how many sample weeks the look ahead takes by default.
- Every difference in sizes above 5 % between the ways has one sentence of cause.

## Tests

None in the product; the script runs in the long-run lane on request.

## Waits for task 85

The default way and the recommendation text (tasks 95 and 103) wait for this table. The table itself waits for nothing but the machine.
