# H2 hub walk 12: raw ids in guided sections

Status: needs-triage; partly done, checked 2026-12-30; left: Most names now read in plain words, but the assumption rows still list internal ids such as electrolyser_new_2030.
Severity: minor
Area: h2 (WALK-E2E-1, WALK-FIX-1: file (known: template-e2e 05))

## What was seen

Guided sections show wind_farm, solar_park, h2_storage, grid_import, process_load, h2_offtake and, in assumptions, electrolyser_new_2030, bess_new_2027.

## Why it matters

Raw ids still show in the H2 templates.

## Suggested fix

Use display names as the staged Sized design table already does.
