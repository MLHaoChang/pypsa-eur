# Shared walk 01: A failed run reads "completed" after the project is reopened

Status: needs-triage
Severity: major
Area: shared layer (e2e-2026-12-22)

## What happens

Solve, make the project infeasible, run (fails), save, open another project, reopen. `/api/simulation/status` answers `status: completed, condition: infeasible, objective: null`; before reopening it said `failed`. The results themselves stay withheld.

## Where

`routers/projects.py` (two load paths and the bundle import) set `completed` whenever any dispatch exists. Save the status in the metadata and restore it there.

## Evidence

Reproduced in-process by the code review. Aborted runs were not tested.
