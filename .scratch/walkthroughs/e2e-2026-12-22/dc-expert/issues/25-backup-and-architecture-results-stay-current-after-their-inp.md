# Backup and Architecture results stay current after their inputs change

Status: needs-triage
Severity: minor
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script; not rechecked in the app)

## What happened

With the section still mounted, IT 36 to 72 MW after Assess leaves the proof reading Pass; so does a changed price after Compare.

## Cause and suggested fix

`DcBackupSection.tsx`, `DcArchitectureSection.tsx:66`. About 8 lines. Not checked: whether moving between panels remounts them. Repro: repro/rev-c/ui
