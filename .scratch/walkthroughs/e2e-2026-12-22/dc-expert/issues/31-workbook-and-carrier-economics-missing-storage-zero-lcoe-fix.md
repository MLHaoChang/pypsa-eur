# Workbook and carrier economics: missing storage, zero LCOE, fixed EUR label

Status: needs-triage
Severity: minor
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script; not rechecked in the app)

## What happened

Three small ones: storage energy, revenue and LCOE read `not_established`; LCOE is 0 where there is cost and no output; an investment case in another currency is labelled EUR.

## Cause and suggested fix

`views_network.py:502-533`, `services/compare/economics.py:710`, `results_workbook/overview.py:231-247`. About 25 lines in all. Repro: repro/rev-d/dump.py, lf.py, usd.py
