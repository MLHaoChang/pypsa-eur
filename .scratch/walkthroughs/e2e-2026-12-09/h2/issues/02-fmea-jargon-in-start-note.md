# H2 hub walk 02: fmea jargon in start note

Status: ready-for-agent
Severity: minor
Area: h2 (WALK-E2E-1, WALK-FIX-1: fix-small (after #2407 merges))
Blocked by #2407.

## What was seen

Guided Start card of both H2 templates says 'Fmea top ranks them, redundancy can add a spare.'

## Why it matters

'Fmea' is an unexplained engine word on the first screen. Known family: template-e2e 05.

## Suggested fix

Reword to plain language ('the electrolyser and fuel cell carry outage data; the failure ranking and a spare-unit option use it'). The text is in project_templates/eh_templates.py, which #2407 changes, so wait for its merge.
