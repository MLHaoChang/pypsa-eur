# One check before a run: every engine in the one list

Status: ready-for-agent
Blocked by: PR 1: -. PR 2: the open PRs in `flow_service.py` (27) and `routers/integrated_design.py` (13), so after waves 1 and 2
Size: 2 PRs: about 500 (new files) and about 400 (the hook)
Can start before the new pages: PR 1 yes, now; no page

Owner, 31 December 2026: PRE-RUN-CHECK-1. Facts: `../solve-years.md` (master 20b89ef806). Builder track: **Checks**. Led by: planning lead. Reviewed by: GK app, GK A2, SP18.

## What

`flow_service.project_flow` is already the one list: the 49 input checks, the reliability study's start, site readiness, the study chain, assumed values, with "confirm" kept per value. It is extended; no second check is built. Missing from it (`../solve-years.md`, last table): the integrated design's run check, the refusals of the three loops, grid readiness. Their texts are found today only when the engine starts.

**PR 1, new file `services/flow_engine_checks.py`:** one function per engine that calls the engine's own check and returns the list's items (`code`, `severity`, `message`, `section`, `source`):
- integrated design: `integrated_design/run.py` `can_run`;
- reliability loop: the start checks of `coupling_loop_runner.py:290` on, moved into a function the route also calls (the move itself is PR 2, the adapter calls the route's function until then);
- sizing loop: `sizing_loop_runner.refusals`;
- margin loop: `margin_loop_runner.py:234`;
- grid readiness: `adequacy/grid_readiness.py`;
- the way: a row of `planning_way.py`'s table that refuses for an engine the run includes becomes an item, with the table's sentence.
Each item belongs to the run kind it stops, so a run without that engine isn't stopped by it (`verdicts` of the list).

**PR 2, the hook:** `flow_service._collect` adds these items; `run_ready` and `verdicts` count them. Each engine's start route calls the same function, so the list and the start can't disagree. `flow_sections.py` gets the new codes.

## Done when

- For every run kind: what the start route refuses is in the list before, word for word; a test starts each engine on a project with one fault per check and compares.
- An engine that isn't part of the run adds nothing.
- A check that could not run reads "could not check", never "no findings".
- The list stays under the time it takes today plus 10 % on the largest template (each engine check is cached as `eh_readiness` is).

## Tests

The comparison above. Mutant: drop one engine's items; let an item of an engine outside the run block.

## Not in it

Which findings stop a run (task 102). The page (tasks 52 and 103).
