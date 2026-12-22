# Status bar reads Idle while a reliability study runs

Status: needs-triage
Severity: minor
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: walk (seen in the app and checked against the API)

## What happened

During Run study the header says 'Running study...' and '1 run active'; the status bar at the bottom says 'Idle' (shots/s02-results.small.png).

## Cause and suggested fix

`StatusBar.tsx` `showRunning` knows solves and the scenario bundle, not the project's study run (`useProjectRun`), which the header reads. About 6 lines. Planned for the fix PR.
