# Applying a cost reference writes EUR amounts into a project whose finance currency is GBP

Status: needs-triage; partly done, checked 2026-12-30; left: Loading reference costs can still write euro prices into a case kept in another currency; only the investment case now warns beside the figures.
Severity: major
Area: IPP and investment (e2e walkthrough 2026-12-22)

## What I saw

`services/library/reference_apply.py:192-205` checks the asset's provenance and the pack, never the project's finance currency. GBP case, `onwind` 2025: 200, `overnight_cost` 1,184,632 (EUR), no currency warning.

## Suggested fix

Refuse with `currency_mismatch`, as for a non-EUR asset. Repro: `../repro/rev-d/test_refs.py.txt::test_gbp`.
