# LCOE divides new-plant cost by all owner energy

Status: needs-triage
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script; not rechecked in the app)

## What happened

Staged: 74.08 EUR/MWh; over new-plant energy only, 1,618. Doubling existing PV output leaves the NPV unchanged and halves the LCOE.

## Cause and suggested fix

`services/finance/engine.py:375-387`, `results/finance_case.py:2775`. Needs a definition decision (GK B, perhaps the owner). Repro: repro/rev-d/lcoe.py
