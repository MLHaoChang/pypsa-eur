# Scenario comparison prices every project at the OPEN project's discount rate

Status: needs-triage
Severity: major
Area: IPP and investment (e2e walkthrough 2026-12-22)

## What I saw

`routers/compare.py:491-540` passes the live solver config to the capacity, dispatch and economics summaries. Two identical saved projects at 5 % and 10 %, the first open: the second's wind CAPEX reads 0.7095 M€/yr (right: 1.1017) and its LCOE equals the first's. The chat tool `compare_scenarios` returns a CAPEX delta of 0.

## Suggested fix

Pass `_project_solver_config(src)` through the three summaries. The docstring calls the old behaviour deliberate; no owner decision found. Repro: `../repro/rev-d/test_compare.py.txt`.
