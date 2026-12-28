# Three report caveats print 'A check with no description yet applies to this case.'

Status: done (#2450; rechecked 2026-12-22 on f11b1555: seen in the app)
Severity: minor
Area: finance (e2e walkthrough 2026-12-09)

## What I saw

Investment case report (IPP, after the run), caveat list. The flags `contract_ends:ppa_pv:2039`, `contract_ends:ppa_wind:2039` and `solve_ppa_irr_multiple_sign_changes` have no entry in `PROJECT_FLAG_WORDS`, so the generic fallback line prints three times. The first two are real information: each PPA stops paying after 2039, inside the 25-year case.

## Why it matters

The user cannot tell what to check, and the PPA ending mid-case is exactly the caveat a finance reader wants (the cash flow after 2039 has no PPA revenue).

## Suggested fix

Add the three entries in `pages/results/investment/financeModel.ts` (fix small, this walk).
