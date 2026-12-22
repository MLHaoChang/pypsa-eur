# Stress & FMEA marks the study out of date after a solve with no edit

Status: needs-triage
Severity: minor
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script; not rechecked in the app)

## What happened

Against owner decision DC-02: Guided and the Expert Summary say 'from the earlier solve', this tab says 'Out of date'.

## Cause and suggested fix

`RamSummary.tsx:19` does not use `studyFromEarlierSolve`. About 8 lines. Planned for the fix PR. Repro: repro/rev-e/parity.test.tsx
