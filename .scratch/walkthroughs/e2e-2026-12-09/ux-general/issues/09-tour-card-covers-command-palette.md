# Guided tour card renders on top of the open command palette

Status: needs-triage (rechecked 2026-12-22: still present)
Severity: minor
Area: ux-general (walkthrough e2e-2026-12-09; found by the UX reviewer on PR #2451)

## What

Step 5. On a new Guided project the tour card stays on screen when Ctrl+K opens the palette and is drawn over the palette results, so the first rows (and their subtitles) are hidden. The user cannot read what they searched for until the tour is skipped.

## Suggested fix

Hide the tour card while the palette is open, or give it a lower stacking layer than the palette. Test: open the palette during the tour and check the results are not covered.
