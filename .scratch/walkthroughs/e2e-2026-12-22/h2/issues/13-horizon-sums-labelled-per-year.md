# H2 and ammonia walk 13: horizon sums labelled per year

Status: needs-triage
Severity: major
Evidence: reproduced in-process by a code-review subagent; not seen live

## What was seen

Staged projects: "Total new investment per year" gets an 18-year sum (88.4 M; the full 2035 fleet costs 7.9 M a year); "Capital cost per year" 95.0 M.

## Where to look

CapacityExpansion.tsx:1014, SummaryTab.tsx:358 with summary.ts:26.

## Repro

`../repro/`: rev-cost/last.py, rev-cost/econ.py
