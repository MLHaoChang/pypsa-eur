# The investment workbook of an out-of-date case carries no mark

Status: done (#3153); merged 2026-12-29, checked against master 2026-12-30
Severity: minor
Area: IPP and investment (e2e walkthrough 2026-12-22)

## What I saw

`services/finance/export_xlsx.py:157`; the results workbook does say "from an earlier run". Summary still prints engine keys (finance-2 08).

## Suggested fix

Write a status row on About and Summary. Repro: `../repro/rev-c/r.py.txt`.
