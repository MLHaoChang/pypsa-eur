# H2 hub walk 12: raw ids in guided sections

Status: needs-triage
Recheck 2026-12-22 (f11b1555): partly fixed: the sized-design table uses names; Loads and Assets still show process_load, wind_farm.
Severity: minor
Area: h2 (WALK-E2E-1, WALK-FIX-1: file (known: template-e2e 05))

## What was seen

Guided sections show wind_farm, solar_park, h2_storage, grid_import, process_load, h2_offtake and, in assumptions, electrolyser_new_2030, bess_new_2027.

## Why it matters

Raw ids still show in the H2 templates.

## Suggested fix

Use display names as the staged Sized design table already does.
