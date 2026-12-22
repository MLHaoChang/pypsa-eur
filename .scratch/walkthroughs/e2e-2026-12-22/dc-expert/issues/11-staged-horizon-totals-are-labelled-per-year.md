# Staged horizon totals are labelled per year

Status: needs-triage
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script; not rechecked in the app); the label was also seen in the walk

## What happened

Staged Build tab: 'Total new investment per year 11.3 M', which is the horizon sum, and a cost waterfall of 577.78 M on an axis reading 'EUR per year'. Summary's 'Capital cost per year' shows the same 11.29 M.

## Cause and suggested fix

`CapacityExpansion.tsx:1012-1022, 1090-1124` and the Summary cost card. About 15 lines. Repro: repro/rev-a/a1.py, c1_capex.test.tsx
