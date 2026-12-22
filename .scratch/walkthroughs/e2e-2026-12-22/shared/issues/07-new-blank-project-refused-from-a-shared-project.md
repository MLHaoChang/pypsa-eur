# Shared walk 07: New project > Blank is refused while a shared project is open

Status: needs-triage
Severity: minor
Area: shared layer (e2e-2026-12-22)

## What happens

`POST /api/network/reset` answers 409 `project_locked` for a viewer and an editor when someone else holds the lock, and 403 for a viewer. The route only gives the session a fresh unbound network.

## Where

`services/_project_write_rules.py` marks it "write active"; also the foreign-lock gate in `main.py`.

## Evidence

409 seen live for both roles; the 403 in-process by the code review.

The 403 was also seen in the browser in both modes.
