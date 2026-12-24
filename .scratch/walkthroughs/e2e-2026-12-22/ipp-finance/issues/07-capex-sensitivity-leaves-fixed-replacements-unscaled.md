# Under the fixed replacement rule the capex sensitivity leaves typed replacements unscaled

Status: needs-triage
Severity: minor
Area: IPP and investment (e2e walkthrough 2026-12-22)

## What I saw

The bar is about € 4.6 m too short on a case with € 10 m and € 30 m replacements, and still pays a battery's replacement when the step sizes the battery to 0. The shipped IPP (`part_lifetimes`) is not affected.

## Suggested fix

Scale the owner's `replacement_capex` too. Touches sensitivity code: after #3033. Repro: `../repro/rev-a/test_capex_fixed_repl.py.txt`.
