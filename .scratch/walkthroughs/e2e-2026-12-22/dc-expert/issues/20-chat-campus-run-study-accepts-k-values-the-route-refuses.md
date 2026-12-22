# Chat campus_run_study accepts k values the route refuses

Status: needs-triage
Severity: minor
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script; not rechecked in the app)

## What happened

k = 5000: the route allows at most 50, the service keeps 5000.

## Cause and suggested fix

Tool schema and `campus_electrical_service.py:2116`. 2 lines. Repro: repro/rev-e/test_k.py
