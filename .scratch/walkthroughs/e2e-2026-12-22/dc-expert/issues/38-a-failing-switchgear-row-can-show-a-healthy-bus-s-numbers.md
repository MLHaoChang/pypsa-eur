# A failing switchgear row can show a healthy bus's numbers

Status: needs-triage
Severity: minor
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script; not rechecked in the app)

## What happened

MV1 fails at 28 kA against 25, but the row reads fail with 45 kA against 50, which is LV1. Only the detail text names MV1.

## Cause and suggested fix

`gridspine/static/campus_compliance.py:366`. About 8 lines (GK A). Repro: repro/rev-b/r2_engine.py
