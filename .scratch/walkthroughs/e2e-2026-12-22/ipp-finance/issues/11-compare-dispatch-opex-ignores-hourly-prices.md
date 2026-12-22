# Compare › Dispatch counts OPEX from the static marginal cost only

Status: needs-triage
Severity: minor
Area: IPP and investment (e2e walkthrough 2026-12-22)

## What I saw

An hourly € 40/MWh series on 43.8 GWh shows 0.0 M; Compare › Economics shows 1.752 M for the same run. Not reached by the IPP template.

## Suggested fix

Reuse `hourly_marginal_cost` from `services/compare/economics.py`. Repro: `../repro/rev-d/test_compare.py.txt`.
