# All-equity case shows DSCR, LLCR, PLCR as 'not established'; the business case says 'n/a: there is no debt'

Status: done (#2459; rechecked 2026-12-22 on f11b1555: seen in the app)
Severity: minor
Area: finance (e2e walkthrough 2026-12-09)

## What I saw

Investment case headline (shot 05): Minimum DSCR, Average DSCR, LLCR, PLCR all read 'not established' for the IPP, which has no debt tranche. The business case beside it reads 'n/a: there is no debt' for the same ratios.

## Why it matters

'Not established' means a number is missing and could be fixed; here none exists. Two tabs of one project word it two ways.

## Suggested fix

Use the same 'n/a: there is no debt' when the debt section has no tranches (`financeModel.ts` KPI rows, `section: 'debt'`). Small, but not started: queue after the wording PR.
