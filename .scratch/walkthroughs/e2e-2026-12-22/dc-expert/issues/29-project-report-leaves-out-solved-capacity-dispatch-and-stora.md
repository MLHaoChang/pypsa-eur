# Project report leaves out solved capacity, dispatch and storage

Status: needs-triage
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script; not rechecked in the app)

## What happened

Staged report: 'no capacity results were read from the current solve' although 6 rows exist. Storage energy is blank on both templates.

## Cause and suggested fix

`services/reports/network_chapters.py` about l.272 and l.293. About 18 lines. Repro: repro/rev-d/test_chapter.py
