# Grid-readiness rows from an outdated study still read pass

Status: needs-triage
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script; not rechecked in the app)

## What happened

Campus Sk 250 to 60 MVA without a rerun: the voltage-stability row stays pass at 52.66 %; after a rerun it is warn at -63.44 %. The headline count does not say it is out of date.

## Cause and suggested fix

`services/adequacy/grid_readiness.py:1413-1467, 3099`. About 20 lines. Repro: repro/rev-b/test_r3.py
