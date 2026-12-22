# A switched-off line or transformer in a loop makes Run infeasible, or optimal with wrong flows

Status: ready-for-agent
Severity: major
Review: GK B
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

walk, live app and script

## What is wrong

PyPSA 1.1.2 without investment periods keeps `active=False` branches in the Kirchhoff loops (`determine_network_topology` drops them only when a period is given) although they have no flow variable. Two parallel lines, one off: infeasible. Four-bus ring with one dead diagonal: status optimal, cost 6000 instead of 1200, all flows 0. Live: importing `repro/walk/tricky.raw` (one open line, one open transformer) and pressing Run gives infeasible; with both dead branches removed it is optimal. `active` is not offered in the panels, so it arrives through an import (.raw, .dgs, .nc, .xlsx). With periods given PyPSA drops the branch; multi-period was not run.

## Fix

Planned for this PR. Red tests: `pypsa-gui/backend/tests/test_inactive_parts.py`; `services/solver/inactive_parts.py` is a stub. Plan sent to GK B, who has not answered (question: install at class level, recommended, or per instance in run_simulation and run_pf).
