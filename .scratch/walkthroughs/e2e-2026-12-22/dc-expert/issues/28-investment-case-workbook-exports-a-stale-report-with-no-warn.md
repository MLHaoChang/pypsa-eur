# Investment-case workbook exports a stale report with no warning

Status: needs-triage (E2E 1 plans to fix this)
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script; not rechecked in the app)

## What happened

WACC changed after the run: the screen says stale; the xlsx has the old NPV and no mention of it.

## Cause and suggested fix

`routers/results.py:3333-3352`, `finance/export_xlsx.py`. About 10 lines. Repro: repro/rev-d/test_stale.py
