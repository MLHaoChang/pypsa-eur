# Equipment schedule is not marked stale after a grid-code change

Status: needs-triage
Severity: minor
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script; not rechecked in the app)

## What happened

EU to SAGC (assumed limits): `grid_code_changed` true, schedule stale false. A rerun changes capacitive compensation from 0 to 1.0 Mvar.

## Cause and suggested fix

`services/equipment_schedule.py:899`. About 5 lines. Repro: repro/rev-b/test_r3.py
