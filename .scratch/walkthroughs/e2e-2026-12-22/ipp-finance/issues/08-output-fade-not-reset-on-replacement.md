# Output fade is not reset when the asset is replaced

Status: needs-triage
Severity: minor
Area: IPP and investment (e2e walkthrough 2026-12-22)

## What I saw

3 %/yr fade, 5-year life: year-6 PV output 3,435 MWh, right 4,000. Energy and revenue are understated.

## Suggested fix

Restart the fade after a whole-asset replacement, or flag it. Repro: `../repro/rev-a/r3_fade_after_replacement.py.txt`.
