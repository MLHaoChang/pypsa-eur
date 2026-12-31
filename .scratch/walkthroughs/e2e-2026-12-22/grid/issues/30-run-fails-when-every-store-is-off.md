# Run fails with an IndexError when every Store is switched off

Status: fixed (claude/all-stores-off)
Severity: minor
Review: GK B
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

script, 2026-12-22, on PyPSA 1.1.2 alone: one bus, one generator, one load and one Store with `active=False`. `n.optimize()` raises `IndexError: index 0 is out of bounds for axis 0 with size 0`. Found in the second-pass review of #3073. Not run through the app.

## What is wrong

PyPSA builds the store constraints although no Store is active.

## Fix

Work around it before the solve, or refuse with a message that names the stores.
