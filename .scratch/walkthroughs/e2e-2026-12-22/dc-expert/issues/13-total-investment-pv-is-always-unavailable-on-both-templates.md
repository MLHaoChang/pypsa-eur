# Total investment (PV) is always unavailable on both templates

Status: needs-triage
Severity: minor
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script; not rechecked in the app)

## What happened

The zero-cost `grid_supply` and `grid_import` have no overnight cost, which makes the whole class unknown. The walk's API reply agrees: `capex_lifetime` null. The PV chart also drops an unresolved class without saying so.

## Cause and suggested fix

`cost_breakdown.py:226-249` (about 10 lines) and `CapacityExpansion.tsx:758-770` (about 8). Repro: repro/rev-a/a1.py
