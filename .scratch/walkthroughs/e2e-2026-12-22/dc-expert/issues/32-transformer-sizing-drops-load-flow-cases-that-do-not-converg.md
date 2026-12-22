# Transformer sizing drops load-flow cases that do not converge

Status: needs-triage
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script; not rechecked in the app)

## What happened

110 MW on 2 x 40 MVA: both N-1 cases diverge, yet the result reads max N-1 0.0, recommended 80 MVA, unconverged hours 0. Needs heavy overload; the shipped templates do not trigger it.

## Cause and suggested fix

`gridspine/static/campus_flow.py:366-377`, `campus_compliance.py:302`. About 30 lines (GK A). Repro: repro/rev-b/r2_engine.py
