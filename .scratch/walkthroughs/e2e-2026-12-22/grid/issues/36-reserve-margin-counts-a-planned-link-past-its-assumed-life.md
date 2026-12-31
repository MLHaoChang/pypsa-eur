# The reserve margin's run check counts a planned link past its assumed life

Status: ready-for-agent
Severity: minor
Rank: C
Review: GK A
Area: solver (found in the review of #3374)

## Evidence

A link with limits per period, an upfront cost and no lifetime reads as in service in 2060 in the run check. The solve ended it after the assumed 25 years.

## What is wrong

`margin_batteries._planned` keeps such a link in service for good. It matters only for plans longer than the assumed lifetime.

## Wanted

`_planned` takes `period_utils.in_service`. In one small PR with issue 35, after #3374 has landed.
