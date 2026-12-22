# Asset costs are cached across projects

Status: needs-triage
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script; not rechecked in the app)

## What happened

With the Capacity expansion tab open, switching project keeps the first project's unit costs: 16.2 M EUR shown, 29.18 M correct.

## Cause and suggested fix

`CapacityExpansion.tsx:183` query key `['asset_costs']` has no project. About 3 lines. Planned for the fix PR. Repro: repro/rev-a/c1_capex.test.tsx
