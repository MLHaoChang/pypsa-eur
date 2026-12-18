# Assess caveats are engine jargon

Status: needs-triage
Severity: polish
Area: dc (walkthrough e2e-2026-12-09), step: Grid study → Backup → Assess

## What happened

Notes read 'Not reproduced from a normal solve: the cap on unserved energy, the zone multiple and the reserve margin are left out of the outage re-run' and 'extendable capacity is frozen at its solved size'. Honest, but 'zone multiple' and 'reserve margin' are unexplained. The result itself (Gensets: Pass, 0 MWh unserved in the 4 h window) is clear.

## Suggested fix

Plain-word the notes in services/adequacy/dc_backup.py (GK A).

Shots: shots/53-assess.small.png
