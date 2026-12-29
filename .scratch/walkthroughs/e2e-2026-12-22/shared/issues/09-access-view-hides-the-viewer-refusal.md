# Shared walk 09: "Access and approvals" does not say a viewer's writes are refused

Status: ready-for-agent
Severity: minor
Area: shared layer (e2e-2026-12-22)

## What happens

For a viewer `GET /api/chat/access` answers no blockers and lists write as needing no approval, while every write is refused `project_view_only`. Display only.

## Where

`harness/access.py`: read the role, add a `project_view_only` blocker, set the rules to blocked.

## Evidence

Reproduced in-process by the code review; the refusals themselves were seen live.

Seen in the browser for a viewer in both modes.
