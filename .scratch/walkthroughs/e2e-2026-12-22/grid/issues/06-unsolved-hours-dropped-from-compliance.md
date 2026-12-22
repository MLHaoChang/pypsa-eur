# Hours and N-1 cases whose load flow has no solution are dropped, so checks read PASS

Status: needs-triage
Severity: major
Review: GK A, high priority (their words)
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

subagent, script in `repro/gridcode/b_nonconverged.py`; not re-run by the walking session

## What is wrong

`static/campus_compliance.py:302` keeps converged hours only; `campus_flow.py:367-377` skips failed cases and `unconverged_hours` counts intact hours only. Peak x2.6: campus_voltage FAIL, 2x125 MVA recommended. Peak x3.2: both N-1 cases unsolved, campus_voltage PASS, 2x80 MVA recommended, unconverged_hours 0. When no hour converges, `idxmax` on an empty frame raises a raw ValueError (`test_service_repro.py`).

## Fix

Fail or unknown, naming the hour and the case; plain refusal when nothing solved. About 30 lines.
