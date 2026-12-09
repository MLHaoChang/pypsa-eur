# Status bar shows "LP objective: EUR 44 m" while the Grid plan says the solve has not run

Status: needs-triage
Severity: polish
Area: grid (e2e walkthrough 2026-12-09)

## What I saw

On the fresh DC project the footer already reads 'LP objective: 44 m' and the Guided step 10 'Yearly cost' card shows EUR 44 m, while the Grid plan says 'the hour-by-hour solve ... has not run yet'. The 44 m is the reliability study's sized-design cost.

## Why it matters

Two words ('solve', 'LP objective') mean two different runs in two places.

## Suggested fix

Name the source in the footer ('Study cost') or hide it until a solve has run.
