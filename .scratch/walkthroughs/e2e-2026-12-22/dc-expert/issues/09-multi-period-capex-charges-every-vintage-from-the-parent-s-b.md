# Multi-period CAPEX charges every vintage from the parent's build year

Status: needs-triage
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script; not rechecked in the app)

## What happened

Only assets with per-period bounds; the stock template is not affected. 2 MW in 2027 and 30 MW in 2035 at 50 k EUR/MW/yr: charged 28.8 M EUR, correct 16.8 M EUR.

## Cause and suggested fix

`services/results/cost_breakdown.py:508-541` ignores `meta['vintage_results']`. About 40 lines. Repro: repro/rev-a/b3_vintage.py
