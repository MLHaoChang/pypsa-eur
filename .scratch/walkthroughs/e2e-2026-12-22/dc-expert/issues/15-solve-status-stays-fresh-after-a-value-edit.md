# Solve status stays fresh after a value edit

Status: needs-triage
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script; not rechecked in the app)

## What happened

Load 30 to 60 MW after a solve: `/simulation/status` says `dispatch: fresh` with the old objective, so the status bar, the Results header and chat `get_simulation_status` show it as current, while the flow says stale.

## Cause and suggested fix

`routers/simulation.py:2082` ignores `kept_run_stale()`. 15 to 30 lines. Repro: repro/rev-e/test_status.py
