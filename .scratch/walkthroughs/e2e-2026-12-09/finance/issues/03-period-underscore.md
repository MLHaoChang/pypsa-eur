# Caveat reads 'negative in period _'

Status: done (#2450; rechecked 2026-12-22 on f11b1555: seen in the app)
Severity: minor
Area: finance (e2e walkthrough 2026-12-09)

## What I saw

Same list: 'The bill value attributed to degradation is negative in period _.' The backend flag is `degradation_bill_value_negative:_` for a single-period case; the wording prints the placeholder.

## Why it matters

A stray underscore reads as a bug in a finance report.

## Suggested fix

In `financeModel.ts` drop 'in period' when the period is `_` (same for `counterfactual_bill_not_established`). Fix small, this walk.
