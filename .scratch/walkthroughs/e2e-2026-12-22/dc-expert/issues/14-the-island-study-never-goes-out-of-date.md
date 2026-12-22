# The island study never goes out of date

Status: needs-triage
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script; not rechecked in the app)

## What happened

Island study with no campus run, then load 10 to 15 MW: still marked current with cost 1400; a re-run gives 2100.

## Cause and suggested fix

`campus_electrical_service.py:2504` stores no network fingerprint. About 25 lines. Repro: repro/rev-e/test_island_stale.py
