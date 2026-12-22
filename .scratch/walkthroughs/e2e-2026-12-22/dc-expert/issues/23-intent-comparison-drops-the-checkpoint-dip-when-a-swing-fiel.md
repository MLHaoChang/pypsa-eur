# Intent comparison drops the checkpoint dip when a swing field is typed

Status: needs-triage
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script; not rechecked in the app)

## What happened

Swing 23.4 to 24.57 MW lowers the battery energy floor from 3.062 to 2.516 MWh.

## Cause and suggested fix

`IntentComparisonSection.tsx:204-206`. About 5 lines. Repro: repro/rev-c/envelope.py
