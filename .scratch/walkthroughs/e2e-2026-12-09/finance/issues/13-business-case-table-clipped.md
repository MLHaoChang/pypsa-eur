# Business-case lines table is wider than the panel at 1440 px

Status: needs-triage
Severity: polish
Area: finance (e2e walkthrough 2026-12-09)

## What I saw

Shot 06: after 'Apply preset' the Price column is cut off at the right edge; Escalation, Years and Basis need a horizontal scroll, and the price hints make rows 6 lines tall.

## Why it matters

The one field the user must fill (revenue price) is at the edge.

## Suggested fix

Wrap the hint under the field, or let the table scroll with a visible shadow. `BusinessCaseLines.tsx`.
