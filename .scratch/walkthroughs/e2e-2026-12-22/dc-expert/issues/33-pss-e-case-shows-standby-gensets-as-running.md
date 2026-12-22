# PSS/E case shows standby gensets as running

Status: needs-triage
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script), and seen in the RAW file the walk exported

## What happened

Gensets at 0 MW are written STAT 1 with machine and governor records, so a grid trip in PSS/E starts with inertia the island study does not credit. Single hub hour 0: GENSET_1 to 4 at 0 MW, STAT 1. No document or owner decision says this is intended (keyword search).

## Cause and suggested fix

`gridspine/static/campus_flow.py:157-170`. PSS/E and PowerFactory writers: check open PRs #3038 and #3039 (same folder) first. Needs a decision: write STAT 0, or warn in the pack's README. About 20 lines. Repro: repro/rev-b/r1_exports.py
