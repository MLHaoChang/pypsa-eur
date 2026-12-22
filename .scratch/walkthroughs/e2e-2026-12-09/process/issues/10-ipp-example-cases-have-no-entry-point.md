# Process walk 10: Renewables IPP: the eight example cases are not reachable; Guided and Expert say 'Project variants: not set'

Status: needs-triage (rechecked 2026-12-22 on f11b1555: still there)
Severity: minor
Area: process (WALK-E2E-1, WALK-FIX-1: file)

## What was seen

IPP issue 04 ships `cases.json` (base + 8 cases: longer PPA, low prices, ...). In the app nothing lists them: Guided section 8 says 'Project variants: not set' and Expert > Scenarios shows one variant. The issue said a 'Create the example's cases' action would follow the sensitivities slice. A search for that wording in the frontend finds nothing.

## Why it matters

The spec sells the template as 'PPA against merchant revenue ... as different sensitivities'. A user has to build each case by hand.

## Suggested fix

Add 'Create the example's cases' to Scenarios (calls the Duplicate-and-change for each declared case), or tell the owner the slice is still open. This is a new feature, so filed.

Files: backend/project_templates/eh_ipp_hybrid/cases.json, services/project_contents.py:127, harness/run_shipped.py
