# gridspine run without the app keeps PyPSA's switched-off branches

Status: fixed (claude/gridspine-alone-inactive)
Severity: minor
Review: GK A
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

reading the code, 2026-12-22

## What is wrong

The fix of issue 01 is installed by the app (`services/solver/inactive_parts.py`). `gridspine/producers/pypsa_nodal.py` solves in the app's process and is covered there; a gridspine driver run on its own keeps a switched-off line or transformer in the Kirchhoff loops.

## Fix

Install the same wrapper from gridspine, or move it there and import it from the app.
