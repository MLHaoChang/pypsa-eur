# Cable loading reads PASS with a worst value of "-- %" and the detail "no cable"

Status: needs-triage
Severity: minor
Area: grid (e2e walkthrough 2026-12-09)

## What I saw

Compliance table: 'Cable loading PASS PASS -- % 100 % no cable ASSUMED equipment rating (not a grid-code clause)'. Nothing was checked, but the verdict is PASS. Next to it, 'Switchgear short circuit' reads NOT RATED as-is and PASS with the assets, which is the right way to show it.

## Why it matters

A PASS that checked nothing reads as a result in a screening whose rule is that unknown never passes.

## Suggested fix

Show 'NOT CHECKED' (or NO LIMIT) when no cable exists. The verdict is made in the engine (GK A), so file.
