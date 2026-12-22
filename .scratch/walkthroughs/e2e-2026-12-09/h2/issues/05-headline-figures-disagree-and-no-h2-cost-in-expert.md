# H2 hub walk 05: headline figures disagree and no h2 cost in expert

Status: needs-triage
Recheck 2026-12-22 (f11b1555): partly fixed: Expert Summary shows the hydrogen cost and the 7.61 M figure; 9.02 M is still the headline total.
Severity: major
Area: h2 (WALK-E2E-1, WALK-FIX-1: file for GR 11 / te 51)

## What was seen

Same solve, three cost figures: Guided 'Yearly cost of this design' EUR 7.6 M; Expert 'Total system cost' EUR 9.02 M; Expert 'New-build capital cost' EUR 6.32 M per year next to 'Capital cost per year' EUR 7.73 M. Guided shows 'Cost of hydrogen EUR 1.6/kg'; Expert Results shows no hydrogen cost at all.

## Why it matters

The user cannot tell which number is the cost. Follow-up of template-e2e 18 (done, follow-ups open). Headline work is GR 11 (#2413) and cost basis te 51 (#2414), so not fixed here.

## Suggested fix

Give every cost label its basis (annualised, period, what is included) and show the hydrogen cost in Expert Summary too.
