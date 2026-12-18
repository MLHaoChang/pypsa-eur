# The Results JSON readers go through ctx_read

Status: needs-triage
Review: GK A
Blocked by: none
Size: S
Gated: GK.

## What

The Results JSON readers that `_results_run` (`pypsa-gui/backend/routers/results.py`) serves read the network without `ctx_read`, as they did on master before provenance-graph 14. During a gated chat write, such a reader can see the live network mid-write. Readers that serve the solve-time copy are not affected, because a copy is never changed after `take`. Route these readers through `services/network_read.ctx_read`, as the workbook views route does.

## Why

GK A (46) accepted the deviation for PR #2409 (provenance-graph 14, ruling on S1) as follow-up debt, after GK A (44)'s earlier ask. Master already carries this risk; PG 14 does not add to it.

## Done when

- every Results JSON reader that reads the live network does so through `ctx_read`;
- a test shows a reader does not see a chat write that is rolled back.
