# A project just created from the template says 'Unsaved changes' / '1 unsaved change' with undo count 1

Status: done (seen 2026-12-22 on f11b1555: a new project reads "Saved 5s ago"; Undo still shows 1)
Severity: minor
Area: dc (walkthrough e2e-2026-12-09), step: Create → first open

## What happened

Straight after Create project (no edit made), the sidebar reads 'Unsaved changes · Autosave on · 5 min', the status bar '1 unsaved change' and Undo shows 1. A new user will wonder what they changed.

## Suggested fix

Find which write is counted after create (the log shows a site-anchor PUT) and mark the project clean once the create sequence ends. Owner: Project setup walkthrough.

Shots: shots/06-after-create.small.png
