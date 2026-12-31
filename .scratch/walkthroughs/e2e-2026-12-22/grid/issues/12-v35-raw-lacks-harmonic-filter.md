# The chosen harmonic filter is in the v33 RAW but not in the v35 RAW

Status: needs-triage
Severity: minor
Review: GK A
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

subagent, script in `repro/exports/camp.py`; not re-run by the walking session

## What is wrong

`psse_pack.py:318`: 1 fixed shunt in v33, 0 in v35 of the same case; README and manifest do not mention the filter.

## Fix

About 6 lines.
