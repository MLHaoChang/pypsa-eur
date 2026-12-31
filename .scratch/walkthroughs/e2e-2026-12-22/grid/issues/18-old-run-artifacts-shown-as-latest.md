# A rerun of the planning study keeps the earlier run's bundles, read-back, capacity and assessments

Status: needs-triage
Severity: major
Review: GK A
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

subagent, script in `repro/planning/r1_stale.py`; not re-run by the walking session

## What is wrong

`drivers/freshness.py:173` SUPERSEDED_ARTIFACTS omits bundle_h*, connection.csv, capacity.csv, screening_h* and lf_*. After a rerun on another dispatch, the old PowerFactory read-back still says 39/39 although angles moved up to 6.7 degrees; old assessments and hours stay listed.

## Fix

Clear them at begin_run when inputs changed, 10-15 lines.
