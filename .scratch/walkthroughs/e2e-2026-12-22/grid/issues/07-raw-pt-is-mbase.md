# RAW generators carry PT = MBASE and PB = 0, so the study's own case cannot serve its load once imported

Status: needs-triage
Severity: major
Review: GK A
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

walk, live app; line reference from the subagent

## What is wrong

`handoff/raw_writer.py` writes PT = MBASE. Case39 hour 19: 8 active machines have PG above PT. Re-imported through the app, active p_nom adds up to 2700 MW against 6251 MW of load, and Run is infeasible. A charging BESS has PG below PB (subagent).

## Fix

Write PT/PB from max_p_mw/min_p_mw or the unit's P_n. Changes golden RAW files. Send to GK A for ruling.
