# A volume-capped PPA is degraded although output stays above its cap

Status: needs-triage
Severity: minor
Area: IPP and investment (e2e walkthrough 2026-12-22)

## What I saw

Cap 50 GWh, output 159 GWh: revenue falls from 3.250 m to 3.163 m by 2039; it should stay flat.

## Suggested fix

Repro: `../repro/rev-b/test_repro_cap.py.txt`.
