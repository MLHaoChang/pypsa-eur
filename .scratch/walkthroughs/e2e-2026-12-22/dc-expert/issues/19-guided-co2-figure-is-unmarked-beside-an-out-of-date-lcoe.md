# Guided CO2 figure is unmarked beside an out-of-date LCOE

Status: needs-triage
Severity: minor
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script; not rechecked in the app)

## What happened

Same run, one tile marked out of date, the other not.

## Cause and suggested fix

`ResultsHeadline.tsx:148`. About 10 lines. Repro: repro/rev-e/parity.test.tsx
