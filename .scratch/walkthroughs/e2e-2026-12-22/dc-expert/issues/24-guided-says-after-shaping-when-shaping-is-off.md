# Guided says after shaping when shaping is off

Status: needs-triage
Severity: minor
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script; not rechecked in the app)

## What happened

Guided advises more battery power; Expert gives the real reason, that shaping is switched off.

## Cause and suggested fix

`hubDesign/loadSmoothingWords.ts:188-192`. About 4 lines. Also there (l.109-114): a blank cut-off or SOC limit is said to come 'from the unit'. Repro: repro/rev-c/ui
