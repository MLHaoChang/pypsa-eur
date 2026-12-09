# After the LP solve the reliability result turns 'Out of date', and Expert Summary says 'No reliability result yet'

Status: ready-for-agent (owner DC-02 (a): a dispatch solve does not invalidate the reliability headline; keep it, labelled "from the earlier solve", also in the DC-12 Expert summary; after #2409 merges)
Severity: major
Area: dc (walkthrough e2e-2026-12-09), step: Results → after the LP solve

## What happened

Run study → results with 0.6 h/yr. Then 'Run the solve' (the only way to get the investment case) → the headline shows 'Out of date' and 'Not all figures describe the current design: Expected shortfall is out of date', with nothing changed by the user. Expert → Results → Summary says 'Reliability: No reliability result yet: set a reliability goal…' although Guided showed one. The three surfaces disagree, and the guided path (study → solve → investment case) forces the user to run the study a second time.

## Suggested fix

Decide whether a dispatch solve should invalidate the reliability result (it re-sizes assets, so maybe yes); if yes, say why in the badge and let Expert Summary show the stale result instead of 'none'. Needs the engine owner (GK A) to say whether the staleness is real.

Shots: shots/16-invest-done.small.png, shots/32-results.small.png
