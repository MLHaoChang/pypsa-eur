# Short ties at 220 kV and above are written with R = X = 0.00000

Status: needs-triage
Severity: minor
Review: GK A
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

subagent, script in `repro/exports/misc.py`; not re-run by the walking session

## What is wrong

`raw_writer.py:558` writes five decimals. 400 kV, 50 m: exact X 3.75e-6 pu, written 0. The draft's bus ties are 10 m. The .seq keeps six digits, so the two files disagree.

## Fix

More digits. Golden files change. Send to GK A.
