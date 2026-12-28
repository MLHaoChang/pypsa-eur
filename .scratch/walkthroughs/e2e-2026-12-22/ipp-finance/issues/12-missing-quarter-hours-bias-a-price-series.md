# A finer price series with missing quarter-hours is averaged over what exists

Status: needs-triage
Severity: minor
Area: IPP and investment (e2e walkthrough 2026-12-22)

## What I saw

`services/commercial/lp_bindings.py:949`: prices 10, 10, 10, 490 with the 490 missing give 10.0; right 130, or the coverage refusal the docstring promises. Function level only.

## Suggested fix

Require the full count per window. Repro: `../repro/rev-d/test_series.py.txt`.
