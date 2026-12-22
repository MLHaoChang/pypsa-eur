# Workbook horizon energy ignores period length

Status: needs-triage (E2E 1 plans to fix the Energy flow total; the storage throughput part stays open)
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script; not rechecked in the app)

## What happened

Staged: Energy flow totals 839,900 MWh, Dispatch in the same file about 5.996 million MWh.

## Cause and suggested fix

`results_workbook/views_network.py:280-285, 352-354`. About 10 lines. Repro: repro/rev-d/test_staged.py, dump.py
