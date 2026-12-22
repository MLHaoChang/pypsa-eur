# H2 hub walk 04: no verdict reason below assumptions

Status: needs-triage
Recheck 2026-12-22 (f11b1555): unchanged: assumptions still come first.
Severity: minor
Area: h2 (WALK-E2E-1, WALK-FIX-1: file)

## What was seen

Section 10 order: VERDICT label, a disclaimer, 'WHAT WE ASSUMED (17)' with five rows, and only then 'No reliability verdict for this site type. Check instead: whether the hydrogen delivery is met and what it costs.'

## Why it matters

A user reading under the VERDICT label meets assumptions first and may not find that there is no verdict by design.

## Suggested fix

Put the no-verdict sentence directly under the VERDICT label, assumptions after. Touches hubDesign/noVerdict.tsx and the results card order, near #2409; owner or builder to decide.
