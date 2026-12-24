# Process walk 02: Readiness says 'The optimisation failed.' and nothing else

Status: needs-triage (rechecked 2026-12-22 on f11b1555: still there, by reading)
Severity: minor
Area: process (WALK-E2E-1, WALK-FIX-1: file)

## What was seen

In Guided section 9 after a failed run the only text is 'The optimisation failed.'. The queue job carries a `condition` ('window must be > 0') and the Solve Queue in Expert would show it, but Guided shows neither the reason nor where to look.

## Why it matters

A Guided user cannot tell a model problem from a damaged project from a solver limit, and has no next step.

## Suggested fix

Show the job's `condition` in plain words under the sentence, and a link 'See the solve queue' (Expert). Readiness card files are close to #2414/#2409 work, so filed rather than fixed.

Files: pages/hubDesign (Readiness run block), components/RunFromReadiness.tsx
