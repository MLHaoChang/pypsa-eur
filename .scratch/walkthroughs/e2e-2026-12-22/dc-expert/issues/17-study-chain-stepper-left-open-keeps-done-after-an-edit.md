# Study-chain stepper left open keeps Done after an edit

Status: needs-triage
Severity: minor
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script; not rechecked in the app)

## What happened

12 s after an edit and a solve the server answers `out_of_date` and the open stepper still reads Done, in both modes.

## Cause and suggested fix

`studyChain/stageChain.tsx:187`: no invalidation covers its key. About 5 lines. Repro: repro/rev-e/stepper.test.tsx
