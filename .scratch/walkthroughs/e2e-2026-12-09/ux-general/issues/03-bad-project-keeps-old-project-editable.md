# Opening a project id that does not exist leaves the previously opened project on screen, with two error messages

Status: needs-triage (rechecked 2026-12-22: still present)
Severity: major
Area: ux-general (walkthrough e2e-2026-12-09)

## What

Step 7. `/app?project=<missing id>` shows a red banner 'Could not open the project. This project no longer exists.' with a Retry button, plus a second toast 'Project not found', while the last project (name, canvas, tabs) stays on screen with Autosave off. Retry cannot succeed for a deleted project, and a user could keep editing a project they did not mean to open.

## Suggested fix

Show one message; clear the project view (or return to Projects) when the id is gone; drop Retry for 404. Touches project loading in the store, so owner triage; the project-management walkthrough owns project open/close.
