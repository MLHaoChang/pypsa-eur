# The terminal value credits a refreshed business-case capex line with one extra year

Status: needs-triage
Severity: minor
Area: IPP and investment (e2e walkthrough 2026-12-22)

## What I saw

The refresh is booked in the new unit's first service year; `remaining_life_terms` reads it as the old unit's last. Capex 600, life 5, 10 years: terminal 148.36, right 0.

## Suggested fix

Confirm the convention: `test_a_refreshed_capex_line_is_valued_from_the_refresh_the_case_pays` pins the present one. Repro: `../repro/rev-a/r1_refresh_terminal.py.txt`.
