# One selected hour that does not solve fails the whole screened study

Status: needs-triage
Severity: minor
Review: GK A
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

subagent, script in `repro/planning/r3.py`; not re-run by the walking session

## What is wrong

`year_study.py:588` screen_n1 raises BaseCaseNotConverged. With screening off the same study completes and marks the hour as not converged.

## Fix

Skip that hour's screening and say so, 15-25 lines.
