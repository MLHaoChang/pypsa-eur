# FMECA and RBD credit retired or inactive units

Status: needs-triage
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script; not rechecked in the app)

## What happened

Staged template with the gensets retired before 2035: FMECA availability stays 0.994556, while COPT unserved energy goes from 0.12 to 17.6 MWh.

## Cause and suggested fix

`services/adequacy/rbd.py:598-855` never reads build year, lifetime or active. About 30 lines plus a decision on which period the RBD stands for (GK A). Repro: repro/rev-a/b1_rbd_inactive.py
