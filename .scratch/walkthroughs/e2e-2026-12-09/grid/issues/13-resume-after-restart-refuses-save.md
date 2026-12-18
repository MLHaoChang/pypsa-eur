# A browser that resumes the stored project after the server forgot it gets "Refusing to overwrite project ... with an empty network"

Status: needs-triage
Severity: minor
Area: grid (e2e walkthrough 2026-12-09)

## What I saw

I seeded the browser's stored current project, opened the app and went to Grid study: a red toast 'Refusing to overwrite project gridwalk-dc (3 buses) with an empty network. Load the project first or reset it explicitly.' with 409 on GET /flow and POST save. Opening the project from the Projects page did not show it. This is reachable by a server restart with a browser tab left open; not confirmed on a real restart.

## Why it matters

The guard works (no data lost), but the toast is the first thing the user sees and names no action they can take.

## Suggested fix

On that 409, load the project (as the Projects page does) instead of toasting, or say 'Reopen the project from Projects'.
