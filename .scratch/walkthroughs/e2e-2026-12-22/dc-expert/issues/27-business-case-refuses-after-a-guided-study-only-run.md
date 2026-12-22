# Business case refuses after a Guided study-only run

Status: needs-triage
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script; not rechecked in the app)

## What happened

The investment case is done from the study's solve; the business case answers `value_flows_not_configured`.

## Cause and suggested fix

`routers/results.py:3698-3700, 3771-3786`. About 20 lines. Repro: repro/rev-d/test_bc2.py
