<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 73 — The connection limit does not compose an energization schedule

Status: needs-triage
Review: GK A
Blocked by: none
Size: S
Source: te 51 (GK A 46 T5)
Severity: wrong figure (staged sites with a schedule)
Area: GK A (engine: `flow_service.import_capacity`, `energization`)

## What

Since te 51, `flow_service.import_capacity` reads the import Links' limit as p_nom × p_max_pu(t), per period. A staged site's energization schedule (`services/adequacy/energization.py`) is applied to `p_max_pu` only for a solve (`apply_energization`, undone after), so the readiness limit, the report's "Grid connection (import limit, not counted)" row and te 18's Summary note read the rating before energization on a site that has a schedule.

## Expected

Where a schedule exists, the limit per snapshot is p_nom × min(p_max_pu(t), E(t) / p_nom), as `apply_energization` writes it, so the per-period figure and the hourly check match what the solve runs. Or, until then, the displayed limit says it is the rating before energization.

## Notes

- The connection row already lists the energized MW per period (`energization`, template-e2e 02b), so Guided shows both figures side by side.
- The solved report's flows are capped by the schedule, so the check can only under-read a breach, never invent one.
