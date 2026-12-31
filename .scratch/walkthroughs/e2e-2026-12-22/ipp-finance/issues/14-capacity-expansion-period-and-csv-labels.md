# Capacity expansion: three KPIs ignore the period selector, and CSV headers name the wrong quantity

Status: needs-triage
Severity: minor
Area: IPP and investment (e2e walkthrough 2026-12-22)

## What I saw

Under "period 2030", new investment, storage CAPEX and curtailment stay horizon sums. CSVs say `annualised_capital_cost` in "Total investment (PV)" mode, and the lines CSV says `EUR_per_MVA_km` for a €/MVA value.

## Suggested fix

Repro: `../repro/rev-c/zz_rev_c_capex.test.tsx.txt`.
