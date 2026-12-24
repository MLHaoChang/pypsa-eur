# The grid-check count stays ready after the grid code changes

Status: needs-triage
Severity: minor
Review: GK B
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

subagent, script in `repro/gridcode/test_service_repro.py`; not re-run by the walking session

## What is wrong

`services/adequacy/grid_readiness.py:3319` returns only `_stale`, not `_grid_code_changed`. After a tighter Q limit is published the count still reads '4 of 4 pass'; a re-run gives 2 of 2. The Expert results panel does show a notice. Related, low: `campus_electrical_service.py:2863` writes the settings only after investing succeeds (injected failure).

## Fix

About 3 lines plus wording.
