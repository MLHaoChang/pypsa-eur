# Summary says "No results yet" for a run that is out of date

Status: done
Model: claude-sonnet-5-5
Review: UX
Blocked by: none
Size: S
Model tier: sonnet.
Gated: UX.
Likely files:
- `pypsa-gui/frontend/src/pages/results/SummaryTab.tsx`
Type: bug

After issue 13 the results readers withhold a stale run's figures and the Results tabs say "Out of date, re-run". UX review (29) found that the Summary tab's empty state still reads "No results yet" for a run that exists but is out of date. The wording should follow `ResultsOutOfDate` (per-project flag) wherever the Summary shows an empty state.

Done when: Summary shows the out-of-date wording while the flag stands and "No results yet" only when there was never a run; a vitest covers both.

## Outcome

te 58 PR 2 (#2226) already switched the Summary empty state to `ResultsOutOfDate` while the flag stands (flag plus a stale optimisation in the flow, as `useResultsOutOfDate` defines it). This issue added the missing tests: "No results yet" for a never-run project and for a leftover flag whose flow is no longer stale; the out-of-date wording, and no "No results yet", while the flag stands.
