# Guided tour popover sits on top of the heading it describes

Status: needs-triage (rechecked 2026-12-22: still present)
Severity: minor
Area: ux-general (walkthrough e2e-2026-12-09)

## What

Step 4. On a new Guided project the tour popover ('1 · Project & site') is anchored over the step heading and the first lines of the step, so the thing it points at is hidden behind it. The 'Every step works by hand' line is shown in the tour and again in the banner right behind it (UM08-CHROME-1 asked for it once).

## Suggested fix

Anchor the popover beside the stepper or below the heading; show the banner only after the tour is skipped.
