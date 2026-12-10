# Results workbook About: `Run | not recorded` and `Run finished at | not recorded` after a normal solve

Status: done (#2514)
Severity: minor
Area: reports (e2e walkthrough 2026-12-09)

## What I saw

The project was solved in the app seconds before (status shows solved_at and solve time), yet the About sheet states the run and finish time as `not recorded`. The IC export and the app both know the solve time.

Why it matters: the workbook is the audit copy; "not recorded" suggests the results are unverified.

Suggested fix: read the finish time from the run status used by the header (`solved_at`).
