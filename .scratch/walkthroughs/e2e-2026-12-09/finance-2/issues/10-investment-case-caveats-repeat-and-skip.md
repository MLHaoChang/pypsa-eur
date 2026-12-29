# Data-centre investment case: caveats repeat, chips say 'skipped' with no why, the IRR is shown before its warning

Status: needs-triage (rechecked 2026-12-22 on f11b1555: still there)
Severity: minor
Area: finance-2 (e2e walkthrough 2026-12-09)

## What I saw

Data-centre and microgrid cases: (a) 'The equity cash flow after tax changes sign more than once, so its IRR is not unique' and the same for the project cash flow, both for an all-equity case where the two are the same row; (b) 'Levelised storage cost is not established: X does not discharge' three times in the caveats and again in both LCOS headline rows; (c) the strip 'Design: skipped, Commercial: skipped, Dispatch modes: skipped, Tax equity: skipped' with no explanation (the workbook has one: 'Not part of the investment case: it values the solve as run'); (d) 'Project IRR, after tax -4.82 %' is printed in the headline with no mark, the warning that it is not unique sits 40 lines below; (e) 'Ups battery', 'bess new' for asset ids (finance 04, 06).

## Why it matters

A long caveat list that says the same thing five times hides the two that matter.

## Suggested fix

Fold equal project and equity sentences into one, give a reason once per asset, move the 'skipped' note into the chip's title, and mark the IRR row when the case has the sign-change flag.

Shots: shots/03-dc-investment-case-dark.small.png
