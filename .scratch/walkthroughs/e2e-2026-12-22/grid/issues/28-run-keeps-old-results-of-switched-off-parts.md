# After Run a switched-off line or load still shows its old results

Status: fixed (claude/switched-off-results)
Severity: major
Review: GK B
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

second-pass review of #3073, through the app: solve, set `active` to false on a line with `PATCH /api/network/_bulk`, solve again. `/api/results/lines` still shows 47 MW on the switched-off 50 MW line.

## What is wrong

PyPSA writes only the active parts' results after a solve, so the rows of a part that was on in an earlier solve keep their old values. Seen for lines and loads. The AC power flow sets them to 0 since #3073 (`inactive_parts.zero_inactive_output`); Run does not.

## Fix

Clear the outputs of the inactive parts after every solve mode: single, rolling, staged and SCLOPF. Test with a part that was on in the previous solve.
