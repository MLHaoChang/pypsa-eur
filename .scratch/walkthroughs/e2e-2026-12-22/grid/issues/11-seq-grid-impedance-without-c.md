# The .seq grid impedance has no voltage factor c

Status: needs-triage
Severity: minor
Review: GK A
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

subagent, script in `repro/exports/misc.py`; not re-run by the walking session

## What is wrong

`seq_writer.py` about line 203: Z = SBASE/Sk. With c on the voltage, Ik is 1.1x high: 17.32 kA against 15.75 kA from pandapower. An ASCC run at 1.0 pu would be right as written. Arithmetic only, no PSS/E run.

## Fix

Needs a GK A ruling, then 1-3 lines or a README note.
