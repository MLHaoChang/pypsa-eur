# Dips and restarts card shows 0 t/yr and a DEMO banner on a project with no process units

Status: needs-triage
Severity: polish
Area: grid (e2e walkthrough 2026-12-09)

## What I saw

Grid code & connection tab, 'Dips and restarts: 0 process units, screening, not dynamics': 'Lost to grid dips 0 t/yr', 'Restart ... 0 t', a DEMO tag saying the dip counts are demo statistics, and an empty table.

## Why it matters

A data centre has no process units, so the card answers a question the project does not ask and makes the page longer.

## Suggested fix

Hide the card, or replace it by one line ('No process units: nothing to restart'), when there are none (CampusDipsRestartSection.tsx).
