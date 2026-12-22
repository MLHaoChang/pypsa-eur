# Canvas asset-grouping toggle is labelled 'Grp' and 'Each'

Status: needs-triage (rechecked 2026-12-22: still present)
Severity: polish
Area: ux-general (walkthrough e2e-2026-12-09)

## What

Step 6 (Expert). The two-state toggle under the canvas controls reads 'Grp' / 'Each' in a narrow vertical pill. The buttons have longer accessible names ('Assets grouped', 'Assets individual') but sighted users see only the abbreviations.

## Suggested fix

Show icons or 'Group' and 'Each' with a visible tooltip. In `pages/TopologyCanvas.tsx`, shared with grid studies.
