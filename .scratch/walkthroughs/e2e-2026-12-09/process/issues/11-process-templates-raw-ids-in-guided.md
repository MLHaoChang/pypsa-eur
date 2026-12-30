# Process walk 11: Raw ids in Guided sections of the process templates: process_load, nh3_delivery, wind_new_2027, grid_import, ore_rom

Status: needs-triage; partly done, checked 2026-12-30; left: some Guided sections of the process examples still show internal ids.
Severity: minor
Area: process (WALK-E2E-1, WALK-FIX-1: file)

## What was seen

Ammonia sections 4, 5, 6 and the Results assumptions list show ids ('process_load', 'nh3_delivery', 'wind_new_2027', 'electrolyser_new_2030') beside plain names; the concentrator Production block shows 'ore_rom'. Known as template-e2e 05 and also H2 walkthrough 12.

## Why it matters

Mixed raw and plain wording; known.

## Suggested fix

Covered by template-e2e 05; no new work here.

Files: hubDesign sections, template_display_names.py
