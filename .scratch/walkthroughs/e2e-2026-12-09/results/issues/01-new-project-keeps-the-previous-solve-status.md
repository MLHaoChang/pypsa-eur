# New project keeps the previous project's solve status: header says 'solved · 3.37 s' above 'No results yet'

Status: done (rechecked on f11b1555, 2026-12-22)
Severity: minor
Area: results (e2e walkthrough 2026-12-09)

## What I saw

Data-centre template, solved. Tab bar '+' > New project > Blank. The new project's Results (Guided) shows 'Not run yet' and 'No results yet', but the header pill reads 'solved · 3.37 s' and `GET /api/simulation/status` answers `completed / optimal / objective 49 382 975` (a time that belongs to an earlier solve of the left project). The result endpoints are right (204).

## Why it matters

Two surfaces disagree about whether anything has run. Anything that reads the status (the header, the assistant) believes a blank project has been solved.

## Cause and fix

`PyPSAService.reset_network(carry="fresh")` cleared the result tables and the solve snapshot but kept `status`, `condition`, `objective`, `solve_time` and `last_failure` of the project being left. Fixed: a fresh reset sets them back to idle unless a solve is running (its worker owns them). `carry="same"` (undo) keeps them. Test: `test_reset_network_solve_status.py`.

Shots: shots/01-new-project-before-fix-light.small.png, shots/02-new-project-after-fix-dark.small.png
