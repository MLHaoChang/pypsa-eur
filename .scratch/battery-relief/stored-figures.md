<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Where a figure of the battery rule is stored, and what marks an old one

The rule changes the expected shortfall, the energy not served, the verdict, the loops' result and a unit's capacity credit. Engine revision 19 (`services/adequacy/engine_revision.py`) marks what was made before it.

| Place | Kept on disk | What marks an old figure |
|---|---|---|
| Energy hub study record (`eh_study_record`) | yes | `reliability_engine` below 3: out of date with its cause, except where the network has no battery that serves hours, or no grid connection with a size |
| Cost curve inside that record | yes | the same record |
| Readers of that record: Results, review, readiness row, provenance graph, report freshness, run gates, assistant | no | they ask `corrected_since` |
| Comparison of scenarios (`routers/compare.py`) | no, reads the other project's record | `outdated(record)` without the network: any older study with a reliability figure reads out of date |
| Monte Carlo, cost curve, cap loop, margin loop, capacity credit started on their own | no, they live with the process | none needed: the process holds one engine |
| Reserve margin of the last solve | yes | not changed by this rule; its note says that it still counts the batteries in full |
| Saved reports and report revisions, exported workbooks, decision studies, run evidence, older snapshots | yes | nothing: `.scratch/engine-check-2026-12-22/issues/e4-05-stored-copies-show-old-figures-unmarked.md`. This rule is a second reason for it |
