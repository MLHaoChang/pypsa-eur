# Shared walk 15: A paused tab shows the other project's values under its own name

Status: needs-triage
Severity: major
Area: shared layer (e2e-2026-12-22)

## What happens

Tab 1 on project A, tab 2 opens project B. Tab 1 shows the banner and its writes are blocked, but its edit form shows 5 MW (B's value) while the list beside it shows 4. In Expert the canvas does the same, and the error is only "Bulk update failed".

## Where

Refuse or hold reads too while the tab is mismatched (`utils/projectMismatch.ts` lets reads through).

## Evidence

Browser, both modes.
