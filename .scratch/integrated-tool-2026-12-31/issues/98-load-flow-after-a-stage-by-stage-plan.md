# Load flow after a stage-by-stage plan

Status: ready-for-agent
Blocked by: task 26 (load flow for every stage); #3615 and #3601 (`ac_pf_service.py`, `validation_service.py`)
Size: 1 PR, about 500 lines
Can start before the new pages: yes, after its blockers; no page

Owner, 31 December 2026: SOLVE-YEARS-2. Facts: `../solve-years.md` (master 20b89ef806). Builder track: **Templates engine (with task 26)**. Led by: planning lead. Reviewed by: GridSpine, GK A2, SP18.

## What

`validation_service.py:1187` refuses the load flow after the plan for both stage-by-stage ways ("the dispatch fix needs a per-period story"). Task 26 gives every stage its own load flow result. This task hands it the stage-by-stage plan: after each stage is decided, its sizes and running are final, so its load flow can run then or at the end; the same code as for all years together, one result per stage.

With a look ahead only the year being decided gets a load flow, never the sample weeks of later years.

## Done when

- A plan in three stages has three load flow results for each of the three ways; where the plans agree, the load flows agree.
- A stage whose load flow doesn't converge is named with its year; the other stages keep their results.
- The refusal `myopic_with_ac_pf` is gone, with its entry in `flow_sections.py` and `issue_titles.py`.

## Tests

The matrix row of task 93. A case where a line enters service in stage 2 and stage 1's load flow doesn't see it.
