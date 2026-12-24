<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 38 The energization timeline says inputs changed when only a solve rule was corrected

Status: ready-for-agent
Size: S
Review: UX
Source: found while merging #3064 with `claude/batch-1222-70` @7d1b487a, 2026-12-24
Evidence: READ-ONLY (from the code; no failing test yet)
Related: 16, 31

## What

A run can be out of date for two reasons: an input was edited, or the app's own solve rules were corrected since (`provenance_graph.runs`, `outdated_rules`). The results band has its own sentence for the second reason (`RULES_CHANGED_TEXT` in `ResultsOutOfDate.tsx`).

The energization timeline has not. `EnergizationTimeline.tsx` shows "Last run (out of date: inputs changed since)" for every `run_state` of `out_of_date`, so it blames an edit that nobody made.

## Fix and acceptance

Wording from UX (68), 2026-12-24:

- [ ] Only a solve rule changed: "Last run (out of date: the app's calculation was corrected since)"
- [ ] An input changed: "Last run (out of date: inputs changed since)", as now
- [ ] The timeline cannot tell which: "Last run (out of date)"
- [ ] A test for each of the three

`useOnlyRulesChanged` (`frontend/src/hooks/`) already reads the project flow's `only_rules_changed`. It answers false while the flow is not loaded, so the third case needs more than that hook alone.

## Files

- `pypsa-gui/frontend/src/components/gridReadiness/EnergizationTimeline.tsx` and its test
- `pypsa-gui/frontend/src/hooks/useOnlyRulesChanged.ts`
