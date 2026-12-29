# A synchronous machine's template edit reaches the fault level and the ledger but not the ranking or the .dyr

Status: needs-triage
Severity: major
Review: GK A
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

subagent, script in `repro/planning/r6_overlay.py`; not re-run by the walking session

## What is wrong

`drivers/year_study.py:522` calls load_unit_params() without the overlay that line 562 uses. H 35.8 to 70: inertia and .dyr unchanged. One bundle holds two x''d values. Reached by chat or PUT templates; no panel calls it.

## Fix

Pass the overlay, about 5 lines.
