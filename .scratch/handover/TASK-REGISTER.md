# Task register

Written by `tools/register.py` on 31 December 2026, 09:47 UTC; don't edit by hand. Everything here, with tests and findings, is in `TASK-REGISTER.json`; the files of each pull request are in `data/pr-files.tsv`. master is `20b89ef806e2`.

**112 tasks**, and 78 open pull requests that belong to no task, 12 branches without a pull request, 17 old drafts.

**Ready does not mean free.** Only UNASSIGNED_READY is free. "Who" is the end of the session's id; its note is `work/<id>.md`. No reservation ends by itself: silence frees nothing.

**Codex** is an additional team. It starts a package after an OFFER in the private coordination issue and its own ACK of exactly that assignment. Before an OFFER and again before the first line of code: `tools/check_assignment.py <assignment id>`.

| Assignment | Task | Branch | Files | State |
|---|---|---|---|---|
| CX-001-r1 | 105 part 1 | `codex/cx-001-scenario-table` | `pypsa-gui/backend/services/scenario_table/**`, `pypsa-gui/backend/tests/test_scenario_table.py`, `doc/release-notes.d/codex-cx-001-scenario-table.md` | IN_DEVELOPMENT |
| CX-002-r1 | 106 part 1 | `codex/cx-002-run-slots` | `pypsa-gui/backend/services/run_slots.py`, `pypsa-gui/backend/tests/test_run_slots.py`, `doc/release-notes.d/codex-cx-002-run-slots.md` | IN_DEVELOPMENT |
| CX-003-r1 | 93 all | `codex/cx-003-planning-way` | `pypsa-gui/backend/services/solver/planning_way.py`, `pypsa-gui/backend/tests/test_planning_way_matrix.py`, `doc/release-notes.d/codex-cx-003-planning-way.md` | IN_DEVELOPMENT |
| CX-004-r1 | 104 all | `codex/cx-004-run-memory` | `pypsa-gui/backend/tests/test_side_by_side_same_figures.py`, `pypsa-gui/backend/smoke/memory_per_run.py`, `.scratch/integrated-tool-2026-12-31/research/memory-per-run.md` | IN_DEVELOPMENT |
| CX-011-r1 | 102 server rules as pure functions | `codex/cx-011-finding-kinds` | `pypsa-gui/backend/services/finding_kinds.py`, `pypsa-gui/backend/tests/test_finding_kinds.py`, `doc/release-notes.d/codex-cx-011-finding-kinds.md` | OFFERED |
| CX-014-r1 | 109 part 1 (server, pure) | `codex/cx-014-compare-many` | `pypsa-gui/backend/services/compare/many.py`, `pypsa-gui/backend/tests/test_compare_many.py`, `doc/release-notes.d/codex-cx-014-compare-many.md` | OFFERED |
| CX-012-r1 | 107 the planner, pure | `codex/cx-012-scenario-runs-plan` | `pypsa-gui/backend/services/scenario_runs/__init__.py`, `pypsa-gui/backend/services/scenario_runs/plan.py`, `pypsa-gui/backend/tests/test_scenario_runs_plan.py`, `doc/release-notes.d/codex-cx-012-scenario-runs-plan.md` | OFFERED |
| CX-013-r1 | 108 the decision, pure | `codex/cx-013-stage-reuse` | `pypsa-gui/backend/services/stage_reuse.py`, `pypsa-gui/backend/tests/test_stage_reuse.py`, `doc/release-notes.d/codex-cx-013-stage-reuse.md` | OFFERED |
| CX-010-r1 | 101 part 1 (cut: without the row of the three ways) | `codex/cx-010-engine-checks` | `pypsa-gui/backend/services/flow_engine_checks.py`, `pypsa-gui/backend/tests/test_flow_engine_checks.py`, `doc/release-notes.d/codex-cx-010-engine-checks.md` | OFFERED |
| CX-015-r1 | 112 whole task (script and note) | `codex/cx-015-one-model-futures` | `pypsa-gui/backend/smoke/one_model_futures.py`, `.scratch/integrated-tool-2026-12-31/research/one-model-for-several-futures.md` | OFFERED |
| CX-040-r1 | 47 data for the series charts (no page) | `codex/cx-040-series-views` | `pypsa-gui/frontend/src/utils/seriesViews.ts`, `pypsa-gui/frontend/src/utils/seriesViews.test.ts`, `doc/release-notes.d/codex-cx-040-series-views.md` | OFFERED |
| CX-041-r1 | 110 what a user types into a scenario cell (no page) | `codex/cx-041-scenario-cells` | `pypsa-gui/frontend/src/utils/scenarioCells.ts`, `pypsa-gui/frontend/src/utils/scenarioCells.test.ts`, `doc/release-notes.d/codex-cx-041-scenario-cells.md` | OFFERED |
| CX-026-r1 | 59 the check behind "carries the taken design" | `codex/cx-026-case-equipment` | `gridspine/readback/case_equipment.py`, `tests/gridspine/test_case_equipment.py`, `doc/release-notes.d/codex-cx-026-case-equipment.md` | OFFERED |
| CX-021-r1 | 33 the pure part | `codex/cx-021-hardest-year` | `pypsa-gui/backend/services/growth_between_years.py`, `pypsa-gui/backend/services/hardest_years.py`, `pypsa-gui/backend/tests/test_growth_between_years.py`, `pypsa-gui/backend/tests/test_hardest_years.py`, `doc/release-notes.d/codex-cx-021-hardest-year.md` | OFFERED |
| CX-023-r1 | 88 the pure rule for PR 1 and PR 2 | `codex/cx-023-load-group-order` | `pypsa-gui/backend/services/load_group_order.py`, `pypsa-gui/backend/tests/test_load_group_order.py`, `doc/release-notes.d/codex-cx-023-load-group-order.md` | OFFERED |
| CX-020-r1 | 91 the pure part of PR 2 and PR 3 | `codex/cx-020-lender-yield` | `pypsa-gui/backend/services/lender_yield.py`, `pypsa-gui/backend/tests/test_lender_yield.py`, `doc/release-notes.d/codex-cx-020-lender-yield.md` | OFFERED |
| CX-022-r1 | 34 the pure part | `codex/cx-022-existing-unit-options` | `pypsa-gui/backend/services/existing_unit_options.py`, `pypsa-gui/backend/tests/test_existing_unit_options.py`, `doc/release-notes.d/codex-cx-022-existing-unit-options.md` | OFFERED |
| CX-027-r1 | 27 measure and pin | `codex/cx-027-site-stages` | `pypsa-gui/backend/tools/measure_site_stages.py`, `pypsa-gui/backend/tests/test_site_seven_stages.py`, `doc/release-notes.d/codex-cx-027-site-stages.md` | OFFERED |
| CX-024-r1 | 90 the pure part of PR 1 and PR 2 | `codex/cx-024-electrolyser-curve` | `pypsa-gui/backend/services/electrolyser_curve.py`, `pypsa-gui/backend/tests/test_electrolyser_curve.py`, `doc/release-notes.d/codex-cx-024-electrolyser-curve.md` | OFFERED |
| CX-025-r1 | 40 the limit itself, not switched on | `codex/cx-025-site-area` | `pypsa-gui/backend/services/solver/site_area.py`, `pypsa-gui/backend/tests/test_solver_site_area.py`, `doc/release-notes.d/codex-cx-025-site-area.md` | OFFERED |
| CX-028-r1 | 70 steam for the industrial plant (also task 36, point "steam") | `codex/cx-028-steam-levels` | `pypsa-gui/backend/services/steam_levels.py`, `pypsa-gui/backend/tests/test_steam_levels.py`, `doc/release-notes.d/codex-cx-028-steam-levels.md` | OFFERED |
| CX-030-r1 | 0 ALT-05, the reader | `codex/cx-030-upload-text` | `pypsa-gui/backend/services/upload_text.py`, `pypsa-gui/backend/tests/test_upload_text.py`, `doc/release-notes.d/codex-cx-030-upload-text.md` | OFFERED |
| CX-031-r1 | 49 reader of an unknown workbook | `codex/cx-031-workbook-scan` | `pypsa-gui/backend/services/workbook_scan.py`, `pypsa-gui/backend/tests/test_workbook_scan.py`, `doc/release-notes.d/codex-cx-031-workbook-scan.md` | OFFERED |
| CX-032-r1 | 49 one list of found values | `codex/cx-032-found-values` | `pypsa-gui/backend/services/found_values.py`, `pypsa-gui/backend/tests/test_found_values.py`, `doc/release-notes.d/codex-cx-032-found-values.md` | OFFERED |
| CX-037-r1 | 0 reading, set A | `none, reading only` |  | OFFERED |
| CX-033-r1 | 47 monthly values and day patterns | `codex/cx-033-calendar-shape` | `pypsa-gui/backend/services/profile_gen/calendar_shape.py`, `pypsa-gui/backend/tests/test_profile_gen_calendar_shape.py`, `doc/release-notes.d/codex-cx-033-calendar-shape.md` | OFFERED |
| CX-034-r1 | 0 owed tests | `codex/cx-034-owed-tests` | `pypsa-gui/backend/tests/test_owed_solve_time_figures.py`, `pypsa-gui/backend/tests/test_owed_study_records.py`, `doc/release-notes.d/codex-cx-034-owed-tests.md` | OFFERED |
| CX-038-r1 | 0 reading, set B | `none, reading only` |  | OFFERED |
| CX-036-r1 | 49 reader of a drawn diagram | `codex/cx-036-diagram-file` | `pypsa-gui/backend/services/diagram_file.py`, `pypsa-gui/backend/tests/test_diagram_file.py`, `doc/release-notes.d/codex-cx-036-diagram-file.md` | OFFERED |
| CX-035-r1 | 0 control strategy, proof by planted faults | `codex/cx-035-control-strategy-tests` | `pypsa-gui/backend/tests/test_control_strategy_mutants.py`, `doc/release-notes.d/codex-cx-035-control-strategy-tests.md` | OFFERED |
| CX-042-r1 | 14 step and progress rules as data (no page) | `codex/cx-042-guided-progress` | `pypsa-gui/frontend/src/utils/guidedProgress.ts`, `pypsa-gui/frontend/src/utils/guidedProgress.test.ts`, `doc/release-notes.d/codex-cx-042-guided-progress.md` | OFFERED |
| CX-043-r1 | 42 search and order of the project list as data (no page) | `codex/cx-043-project-search` | `pypsa-gui/frontend/src/utils/projectSearch.ts`, `pypsa-gui/frontend/src/utils/projectSearch.test.ts`, `doc/release-notes.d/codex-cx-043-project-search.md` | OFFERED |
| CX-044-r1 | 85 the sentence on the result (no page) | `codex/cx-044-hours-calculated` | `pypsa-gui/frontend/src/utils/hoursCalculated.ts`, `pypsa-gui/frontend/src/utils/hoursCalculated.test.ts`, `doc/release-notes.d/codex-cx-044-hours-calculated.md` | OFFERED |
| CX-045-r1 | 0 tests only, for four files that decide something and have none | `codex/cx-045-tests-for-deciding-files` | `pypsa-gui/frontend/src/pages/results/carrierAliases.test.ts`, `pypsa-gui/frontend/src/utils/projectMismatch.test.ts`, `pypsa-gui/frontend/src/components/timeBase/timeBaseWords.test.ts`, `pypsa-gui/frontend/src/utils/readableTime.test.ts` | OFFERED |
| CX-046-r1 | 14 a measurement, no product code | `codex/cx-046-request-audit` | `pypsa-gui/frontend/scripts/query-key-audit.mjs`, `.scratch/integrated-tool-2026-12-31/research/front-end-requests.md` | OFFERED |
| CX-048-r1 | 13 slice 3: the shared table | `codex/cx-048-data-table` | `pypsa-gui/frontend/src/ui/table/**`, `pypsa-gui/frontend/src/texts/parts/table.ts`, `doc/release-notes.d/codex-cx-048-data-table.md` | OFFERED |
| CX-049-r1 | 13 slice 4a: chart frame and bars | `codex/cx-049-chart-frame` | `pypsa-gui/frontend/src/ui/charts/frame/**`, `pypsa-gui/frontend/src/texts/parts/charts.ts`, `doc/release-notes.d/codex-cx-049-chart-frame.md` | OFFERED |
| CX-050-r1 | 13 slice 4b: a value over the years | `codex/cx-050-value-over-years` | `pypsa-gui/frontend/src/ui/charts/years/**`, `pypsa-gui/frontend/src/texts/parts/valueOverYears.ts`, `doc/release-notes.d/codex-cx-050-value-over-years.md` | OFFERED |
| CX-051-r1 | 13 slice 4c: a series over the hours | `codex/cx-051-series-over-time` | `pypsa-gui/frontend/src/ui/charts/time/**`, `pypsa-gui/frontend/src/texts/parts/seriesOverTime.ts`, `doc/release-notes.d/codex-cx-051-series-over-time.md` | OFFERED |
| CX-052-r1 | 78 the server part of the library shelves | `codex/cx-052-library-shelves` | `pypsa-gui/backend/services/library/shelves.py`, `pypsa-gui/backend/tests/test_library_shelves.py`, `doc/release-notes.d/codex-cx-052-library-shelves.md` | OFFERED |
| CX-053-r1 | 42 the server part of the project cards | `codex/cx-053-project-cards` | `pypsa-gui/backend/services/project_cards.py`, `pypsa-gui/backend/tests/test_project_cards.py`, `doc/release-notes.d/codex-cx-053-project-cards.md` | OFFERED |
| CX-054-r1 | 78 slice 1: library home, search, shelves | `codex/cx-054-library-home` | `pypsa-gui/frontend/src/pages/library/api.ts`, `pypsa-gui/frontend/src/pages/library/libraryStore.ts`, `pypsa-gui/frontend/src/pages/library/home/**`, `pypsa-gui/frontend/src/pages/library/shelf/**`, `pypsa-gui/frontend/src/texts/pages/library.ts`, `doc/release-notes.d/codex-cx-054-library-home.md` | OFFERED |
| CX-055-r1 | 58 slice 1 and a part of 2: the list of reports and a new report | `codex/cx-055-reports-page` | `pypsa-gui/frontend/src/pages/project/reports/list/**`, `pypsa-gui/frontend/src/pages/project/reports/new/**`, `pypsa-gui/frontend/src/texts/pages/reports.ts`, `doc/release-notes.d/codex-cx-055-reports-page.md` | OFFERED |
| CX-056-r1 | 42 slice 1: your projects | `codex/cx-056-start-projects` | `pypsa-gui/frontend/src/pages/start/projects/**`, `pypsa-gui/frontend/src/texts/pages/startProjects.ts`, `doc/release-notes.d/codex-cx-056-start-projects.md` | OFFERED |
| CX-057-r1 | 15 slice 1: the states as shared parts (without the phone page) | `codex/cx-057-ui-states` | `pypsa-gui/frontend/src/ui/states/**`, `pypsa-gui/frontend/src/texts/parts/states.ts`, `doc/release-notes.d/codex-cx-057-ui-states.md` | RESERVED_CODEX |
| CX-058-r1 | 42 slice 2: what do you want to plan, and how to begin | `codex/cx-058-start-new` | `pypsa-gui/frontend/src/pages/start/new/**`, `pypsa-gui/frontend/src/texts/pages/startNew.ts`, `doc/release-notes.d/codex-cx-058-start-new.md` | RESERVED_CODEX |
| CX-059-r1 | 45 slice 1: the step shell and step 1, Place | `codex/cx-059-guided-place` | `pypsa-gui/frontend/src/pages/guided/shell/**`, `pypsa-gui/frontend/src/pages/guided/place/**`, `pypsa-gui/frontend/src/texts/pages/guidedPlace.ts`, `pypsa-gui/frontend/src/texts/fields/place.ts`, `doc/release-notes.d/codex-cx-059-guided-place.md` | RESERVED_CODEX |
| CX-060-r1 | 46 part 1 of step 2: the years, the chart and the table | `codex/cx-060-guided-years` | `pypsa-gui/frontend/src/pages/guided/years/**`, `pypsa-gui/frontend/src/texts/pages/guidedYears.ts`, `pypsa-gui/frontend/src/texts/fields/years.ts`, `doc/release-notes.d/codex-cx-060-guided-years.md` | RESERVED_CODEX |
| CX-061-r1 | 46 part 2 of step 2: one load opened, and what must never stop | `codex/cx-061-guided-load` | `pypsa-gui/frontend/src/pages/guided/load/**`, `pypsa-gui/frontend/src/texts/pages/guidedLoad.ts`, `pypsa-gui/frontend/src/texts/fields/load.ts`, `doc/release-notes.d/codex-cx-061-guided-load.md` | RESERVED_CODEX |
| CX-065-r1 | 103 slice 1: the page "Calculation settings" for Guided and Expert | `codex/cx-065-calculation-settings` | `pypsa-gui/frontend/src/pages/settings-calculation/**`, `pypsa-gui/frontend/src/texts/pages/calculationSettings.ts`, `pypsa-gui/frontend/src/texts/fields/calculation.ts`, `doc/release-notes.d/codex-cx-065-calculation-settings.md` | RESERVED_CODEX |

**Why earlier counts differed** (96 entries on the public board, 112 tasks in the private list, 12 differences):

1. 96 was 92 tasks and 4 extra entries. Tasks 93 to 112 came later; three of the extras became tasks among them, the fourth is the assistant test (#3633). So 112 is right.
2. The old board read its stages from a list kept by hand that was hours behind GitHub: tasks looked free or not started that had a builder, a branch or a pull request (among them 06, 82, 83, 84, 87, 89, 92). We don't have Codex's list of the 12, so they are not ticked off one by one.
3. Now one script writes this board from GitHub and `data/assignments.json`; `TASKS.md` only points here.

| Status | Tasks | Meaning |
|---|---|---|
| UNASSIGNED_READY | 0 | nobody has it, can start |
| RESERVED_CODEX | 25 | given to Codex, not acknowledged yet |
| ASSIGNED_WAITING | 6 | given to someone, not started |
| IN_DEVELOPMENT | 10 | being built |
| UNPUBLISHED_WORK | 0 | being built, code not on GitHub yet |
| PR_SUBMITTED | 3 | pull request open, no review yet |
| CHANGES_REQUESTED | 0 | the builder has to change something |
| IN_REVIEW | 6 | reviews under way |
| APPROVED | 1 | all reviews in, not in a batch |
| AWAITING_CI | 1 | tests are running |
| AWAITING_MERGE | 1 | approved and planned for the next batch |
| MERGED | 1 | live on master |
| BLOCKED | 58 | waits for other work, nobody has started |
| OWNER_DECISION | 0 | waits for the owner |

## RESERVED_CODEX (25)

| No. | Task | Platform | Who | Change | Waits for | Still to do | Codex | If it is handed on |
|---|---|---|---|---|---|---|---|---|
| [14](../../.scratch/integrated-tool-2026-12-31/issues/14-page-frame-step-list-header-mode-switch-undo-lock.md) | Page frame: step list, header, mode switch, undo, lock | codex CX-042-r1 | - | - | 13, 09 | the rest stays with Claude and waits for what the issue names | RESERVED: CX-046-r1 (The same data asked for twice: an audit script and its list) reserved for CODEX-B | - |
| [15](../../.scratch/integrated-tool-2026-12-31/issues/15-states-as-shared-parts-small-window-and-phone.md) | States as shared parts, small window and phone | codex CX-057-r1 | - | - | 13 | the rest stays with Claude and waits for what the issue names | RESERVED: CX-057-r1 (States: empty, loading, calculating, partly finished, failed, out of date, goal missed, not decided, view only, no map, small window) reserved for CODEX-B | - |
| [27](../../.scratch/integrated-tool-2026-12-31/issues/27-remove-the-limits-that-stop-large-sites.md) | Remove the limits that stop large sites | codex CX-027-r1 | - | - | 25 | the rest stays with Claude and waits for what the issue names | RESERVED: CX-027-r1 (seven expansion years and 100 MW: what stops, what works (the one package with real solves)) reserved for CODEX-A | - |
| [33](../../.scratch/integrated-tool-2026-12-31/issues/33-growth-and-the-hardest-year-of-each-stage.md) | Growth and the hardest year of each stage | codex CX-021-r1 | - | - | 25, 30 | the rest stays with Claude and waits for what the issue names | RESERVED: CX-021-r1 (growth between the years, and which years of a stage must be judged) reserved for CODEX-A | - |
| [34](../../.scratch/integrated-tool-2026-12-31/issues/34-existing-equipment-retire-replace-convert-overhaul.md) | Existing equipment: retire, replace, convert, overhaul | codex CX-022-r1 | - | - | 25 | the rest stays with Claude and waits for what the issue names | RESERVED: CX-022-r1 (keep, overhaul, convert, replace or retire an existing unit: years and cost) reserved for CODEX-A | - |
| [40](../../.scratch/integrated-tool-2026-12-31/issues/40-site-area-as-a-soft-limit-in-the-optimisation.md) | Site area as a soft limit in the optimisation | codex CX-025-r1 | - | - | 06, 25, 34 | the rest stays with Claude and waits for what the issue names | RESERVED: CX-025-r1 (the site's area as a soft limit in the least-cost calculation) reserved for CODEX-A | - |
| [42](../../.scratch/integrated-tool-2026-12-31/issues/42-start-page.md) | Start page | codex CX-043-r1 | - | - | 14 | the rest stays with Claude and waits for what the issue names | RESERVED: CX-058-r1 (Start page 2: eight kinds of site, how to begin, create the project) reserved for CODEX-B | - |
| [45](../../.scratch/integrated-tool-2026-12-31/issues/45-guided-steps-1-to-3-place-years-site-today.md) | Guided steps 1 to 3: place, years, site today | codex CX-059-r1 | - | - | 20, 25, 34 | the rest stays with Claude and waits for what the issue names | RESERVED: CX-059-r1 (Guided 1: the shell of every step, and the place of the site) reserved for CODEX-B | - |
| [46](../../.scratch/integrated-tool-2026-12-31/issues/46-guided-steps-4-and-5-needs-products-growth.md) | Guided steps 4 and 5: needs, products, growth | codex CX-060-r1 | - | - | 45, 33, 36 | the rest stays with Claude and waits for what the issue names | RESERVED: CX-061-r1 (Guided 2b: one load in detail, what must never stop, all kinds of energy) reserved for CODEX-B | - |
| [47](../../.scratch/integrated-tool-2026-12-31/issues/47-guided-step-6-one-time-series-editor-for-both-modes.md) | Guided step 6: one time series editor for both modes | codex CX-040-r1 | - | - | 14, 08 | the rest stays with Claude and waits for what the issue names | RESERVED: CX-033-r1 (A time series from twelve months and a typical day) reserved for CODEX-C | - |
| [49](../../.scratch/integrated-tool-2026-12-31/issues/49-import-from-a-grid-code-a-workbook-or-a-diagram.md) | Import from a grid code, a workbook or a diagram | codex CX-031-r1 | - | - | 45, 47 | the rest stays with Claude and waits for what the issue names | RESERVED: CX-036-r1 (Read a single line diagram drawn in draw.io) reserved for CODEX-C | - |
| [58](../../.scratch/integrated-tool-2026-12-31/issues/58-reports-and-the-result-workbook.md) | Reports and the result workbook | codex CX-055-r1 | - | - | 53, 37 | the rest stays with Claude and waits for what the issue names | RESERVED: CX-055-r1 (Reports page 1: list, make a report, follow the job, download) reserved for CODEX-C | - |
| [59](../../.scratch/integrated-tool-2026-12-31/issues/59-files-for-the-grid-operator.md) | Files for the grid operator | codex CX-026-r1 | - | - | 56 | the rest stays with Claude and waits for what the issue names | RESERVED: CX-026-r1 (does the exported grid file hold the design it says it holds?) reserved for CODEX-C | - |
| [70](../../.scratch/integrated-tool-2026-12-31/issues/70-new-template-industrial-plant.md) | New template: Industrial plant | codex CX-028-r1 | - | - | 27, 33, 34, 36 | the rest stays with Claude and waits for what the issue names | RESERVED: CX-028-r1 (steam in tonnes per hour, energy and let-down between two pressures) reserved for CODEX-A | - |
| [78](../../.scratch/integrated-tool-2026-12-31/issues/78-library-pages-in-the-new-design.md) | Library pages in the new design | codex CX-052-r1 | - | - | 14, 76 | the rest stays with Claude and waits for what the issue names | RESERVED: CX-054-r1 (Library pages 1: home, search in plain words, shelf as cards and as table) reserved for CODEX-C | - |
| [88](../../.scratch/integrated-tool-2026-12-31/issues/88-groups-of-loads-with-an-order.md) | Groups of loads, each with its own rule, switched off in order | codex CX-023-r1 | - | - | 10, 25, 29 | the rest stays with Claude and waits for what the issue names | RESERVED: CX-023-r1 (groups of loads, switched off in an order, with a limit for each break) reserved for CODEX-A | - |
| [90](../../.scratch/integrated-tool-2026-12-31/issues/90-electrolyser-and-synthesis-as-real-machines.md) | Electrolyser and synthesis as real machines | codex CX-024-r1 | - | - | 25, 76 | the rest stays with Claude and waits for what the issue names | RESERVED: CX-024-r1 (an electrolyser with smallest load, standby, part load and stack change) reserved for CODEX-A | - |
| [91](../../.scratch/integrated-tool-2026-12-31/issues/91-wind-and-solar-with-battery-as-a-lender-reads-it.md) | Wind and solar with battery, as a lender reads it | codex CX-020-r1 | - | - | 25 | the rest stays with Claude and waits for what the issue names | RESERVED: CX-020-r1 (a poor year's yield (P90) and the debt it carries) reserved for CODEX-A | - |
| [101](../../.scratch/integrated-tool-2026-12-31/issues/101-one-check-before-a-run-every-engine-in-the-one-list.md) | One check before a run: every engine in the one list | codex CX-010-r1 | - | - | - | part 1: new files; part 2 after the open PRs in flow_service.py | RESERVED: CX-010-r1 (Engine checks as items of the one list) reserved for CODEX-C | part 1: later candidate for Codex, by OFFER only |
| [102](../../.scratch/integrated-tool-2026-12-31/issues/102-an-unusual-value-is-confirmed-before-the-run.md) | An unusual value is confirmed before the run | codex CX-011-r1 | - | - | 101 | everything; the owner has decided: one button confirms all | RESERVED: CX-011-r1 (Kinds of findings and the confirmation rule) reserved for CODEX-C | after 101 |
| [103](../../.scratch/integrated-tool-2026-12-31/issues/103-the-page-calculation-settings-directly-before-calculate.md) | The page "Calculation settings", directly before Calculate | codex CX-065-r1 | - | - | 14, 16, 93, 94 | everything; also after 14, 16, 93, 94 | RESERVED: CX-065-r1 (Calculation settings: how the years are planned, which hours, what the run contains) reserved for CODEX-A | after the yes and its blockers |
| [107](../../.scratch/integrated-tool-2026-12-31/issues/107-calculate-all-one-check-one-confirmation.md) | Calculate all: one check, one confirmation, every scenario | codex CX-012-r1 | - | - | 105, 106, 101, 102 | the rest of the task stays with Claude and waits for what the issue names | RESERVED: CX-012-r1 (What "calculate all" starts, skips and shows once) reserved for CODEX-A | - |
| [108](../../.scratch/integrated-tool-2026-12-31/issues/108-a-scenario-does-not-calculate-again-what-its-change-cannot-reach.md) | A scenario doesn't calculate again what its change can't reach | codex CX-013-r1 | - | - | 28, 37, 107 | the rest of the task stays with Claude and waits for what the issue names | RESERVED: CX-013-r1 (Which stages a scenario can take from its parent) reserved for CODEX-A | - |
| [109](../../.scratch/integrated-tool-2026-12-31/issues/109-compare-every-scenario-table-charts-differences-export.md) | Compare every scenario: table, charts, differences to the base, export | codex CX-014-r1 | - | - | 12 | the rest of the task stays with Claude and waits for what the issue names | RESERVED: CX-014-r1 (Compare any number of results, with differences to the base) reserved for CODEX-C | - |
| [112](../../.scratch/integrated-tool-2026-12-31/issues/112-one-design-for-several-futures-as-one-model.md) | One design for several futures, as one model: check and prototype | codex CX-015-r1 | - | - | 104, 25 | the rest of the task stays with Claude and waits for what the issue names | RESERVED: CX-015-r1 (One design for several futures as one model: prototype and note) reserved for CODEX-A | - |

## ASSIGNED_WAITING (6)

| No. | Task | Platform | Who | Change | Waits for | Still to do | Codex | If it is handed on |
|---|---|---|---|---|---|---|---|---|
| [07](../../.scratch/integrated-tool-2026-12-31/issues/07-shape-connection.md) | Shape: connection | claude | `dZnKQeaV` | - | 04 | everything; starts when 04 is live | WAIT: second shape of the same builder | free to take when 04 is live |
| [08](../../.scratch/integrated-tool-2026-12-31/issues/08-shape-time-step.md) | Shape: time step | claude | `FysThY9J` | - | 05 | everything; plan answered by GK A2; waits for #3602 | WAIT: same builder as 05 | free to take when #3602 is live |
| [09](../../.scratch/integrated-tool-2026-12-31/issues/09-shape-taken-design-and-stored-undo.md) | Shape: taken design and stored undo | claude | `dZnKQeaV` | - | 04 | everything; plan answered by GK A2, second pass and Security (their points are in the notes in work/) | WAIT: same builder as 04; starts on 04 | free to take when 04 is live; read the reviewers' points first |
| [10](../../.scratch/integrated-tool-2026-12-31/issues/10-shape-need-product-and-goal.md) | Shape: need, product and goal | claude | `FysThY9J` | - | 04 | everything; waits for #3607 | WAIT: same builder as 05 | free to take when 04 is live |
| [84](../../.scratch/integrated-tool-2026-12-31/issues/84-a-missed-product-costs-its-own-price.md) | A missed product costs its own price | claude | `QD9oz9dA` | - | #3295 or #3231, whichever changes `eh_staged_hubs.py` first | everything; after #3295 or #3231, whichever changes eh_staged_hubs.py first | WAIT: same builder as 89 | free to take after its blocker |
| [94](../../.scratch/integrated-tool-2026-12-31/issues/94-measure-the-three-ways-on-every-site-in-stages.md) | Measure the three ways on every site in stages | claude | `g7cgycg6` | - | 85 | everything; same runs and same table as 85 part 1 | WAIT: with 85's builder | with 85 |

## IN_DEVELOPMENT (10)

| No. | Task | Platform | Who | Change | Waits for | Still to do | Codex | If it is handed on |
|---|---|---|---|---|---|---|---|---|
| [03](../../.scratch/integrated-tool-2026-12-31/issues/03-open-engine-changes-land.md) | Open engine changes land | none | - | - | - | collects the changes that were open when the plan was made; every one has its own entry (kind open-change) | WAIT: each open change has its own builder | see the entries of kind open-change and PRS.md |
| [06](../../.scratch/integrated-tool-2026-12-31/issues/06-shape-space-of-one-unit-per-kind.md) | Shape: space of one unit per kind | claude | `RbYATLge` | `claude/unit-space` | - | pull request and reviews after #3600; then the follow-up for sites with more than 120 units (not started) | WAIT: reserved: the map builder has it, that is why "Ready" was wrong; waits for #3600 | open the pull request from its branch once #3600 is live |
| [13](../../.scratch/integrated-tool-2026-12-31/issues/13-shared-parts-colours-type-rows-cards-tables-charts.md) | Shared parts: colours, type, rows, cards, tables, charts | claude CX-048-r1 | - | - | - | everything; written order in claude/page-lead-orders | WAIT: design approved 31 December (DESIGN-APPROVED-1); slices 1, 2 and task 14: session 9F9YXk; slices 3, 4: CX-048 to CX-051 | first page task after the yes |
| [25](../../.scratch/integrated-tool-2026-12-31/issues/25-one-calculation-path-for-all-templates.md) | One calculation path for all templates | claude | `KKejDsvN` | `claude/task-25-one-path-plan`, `claude/loops-judge-every-stage` | 04, 05, 10, 02, 03 | issue 53 on #3317 after #3295; slices 1 to 7 of the plan; slice 3 waits for the planning lead's word; losses of the staged data centre: the owner has said yes, same builder | WAIT: builder at work; code waits for #3317 and #3295 | take over both branches; plan first |
| [77](../../.scratch/integrated-tool-2026-12-31/issues/77-library-gaps-closed-quality-visible.md) | Library: gaps closed, quality visible | claude | `xZdT9vfc` | - | 76 | price paths over the years, US values, quality of each value; after 76 | WAIT: same builder as 76 | continue after 76 |
| [85](../../.scratch/integrated-tool-2026-12-31/issues/85-the-full-year-by-default.md) | The full year by default, for every template | claude CX-044-r1 | `g7cgycg6` | - | - | PR 1: measurement; PR 2 after #3416; the rest after 25 slice 3 | WAIT: long runs on the builder's machine; nothing pushed yet | continue from its notes |
| [93](../../.scratch/integrated-tool-2026-12-31/issues/93-the-three-ways-in-one-place-and-a-test-of-every-engine.md) | The three ways in one place, and a test of every engine with each | codex CX-003-r1 | - | - | - | everything, new files only | ACKNOWLEDGE: acknowledged by Codex 08:50Z, in work | - |
| [104](../../.scratch/integrated-tool-2026-12-31/issues/104-measure-a-runs-memory-and-prove-side-by-side.md) | Measure a run's memory, and prove that side by side gives the same figures | codex CX-004-r1 | - | - | - | everything, new files only | ACKNOWLEDGE: acknowledged by Codex 08:50Z, in work | - |
| [105](../../.scratch/integrated-tool-2026-12-31/issues/105-the-scenario-table-what-differs-filled-once.md) | The scenario table: what differs, filled once | codex CX-001-r1 | - | - | 11, 37 | part 1: new files; part 2 after 11 and 37 | ACKNOWLEDGE: part 1 acknowledged by Codex 08:35Z, in work | - |
| [106](../../.scratch/integrated-tool-2026-12-31/issues/106-as-many-at-once-as-the-machine-holds.md) | As many at once as the machine holds, the rest waits | codex CX-002-r1 | - | - | 104, 29, 30 | part 1: new file; part 2 after 104 and the open PRs in solve_queue.py; part 3 after 29, 30 | ACKNOWLEDGE: part 1 acknowledged by Codex 08:36Z, in work | - |

## PR_SUBMITTED (3)

| No. | Task | Platform | Who | Change | Waits for | Still to do | Codex | If it is handed on |
|---|---|---|---|---|---|---|---|---|
| [80](../../.scratch/integrated-tool-2026-12-31/issues/80-concentrator-several-users-on-one-site-each-with-a-goal.md) | Concentrator: several users on one site, each with a goal | claude | `63A2hNvd` | [#3631](https://github.com/MLHaoChang/pypsa-eur/pull/3631) | 25 | reviews; lands after the reliability changes that share its files; then the rest of the issue | WAIT: builder at work | drive #3631 |
| [89](../../.scratch/integrated-tool-2026-12-31/issues/89-one-default-per-parameter.md) | One default per parameter | claude | `QD9oz9dA` | [#3629](https://github.com/MLHaoChang/pypsa-eur/pull/3629) | - | reviews; part 2: the owner's values (planned branch claude/new-battery-four-hours, not there yet) | WAIT: builder at work | drive #3629, then part 2 |
| [92](../../.scratch/integrated-tool-2026-12-31/issues/92-sites-in-the-united-states.md) | Sites in the United States | claude | `UiSoSBt6` | [#3620](https://github.com/MLHaoChang/pypsa-eur/pull/3620) | - | reviews; 1b input fields; 2a region names (after 77); 2b US voltages; 3 US start (after 45) | WAIT: builder at work | drive #3620, then 1b |

## IN_REVIEW (6)

| No. | Task | Platform | Who | Change | Waits for | Still to do | Codex | If it is handed on |
|---|---|---|---|---|---|---|---|---|
| [02](../../.scratch/integrated-tool-2026-12-31/issues/02-the-five-faults-that-can-show-a-false-pass.md) | The five faults that can show a false pass | claude | `gJeq1hCR` | [#3606](https://github.com/MLHaoChang/pypsa-eur/pull/3606), `claude/unit-trip-every-source` | - | faults 2, 3, 4 (weak loads by size, backup proof per period, recording gap); finish fault 5 | WAIT: two builders of this team are on it | finish #3606 first, then fault 5 from its branch, then 2 to 4 |
| [17](../../.scratch/integrated-tool-2026-12-31/issues/17-realistic-models-and-example-sites-filled.md) | Realistic models and example sites filled | claude | `RbYATLge` | [#3600](https://github.com/MLHaoChang/pypsa-eur/pull/3600) | 06 | realistic models; the parts that are pages | WAIT: #3600 is planned for batch 88; the rest waits for the owner | after the yes: rest of the task, with 06 |
| [26](../../.scratch/integrated-tool-2026-12-31/issues/26-load-flow-for-every-stage.md) | Load flow for every stage | claude | `oXUbTB8R` | [#3601](https://github.com/MLHaoChang/pypsa-eur/pull/3601), [#3615](https://github.com/MLHaoChang/pypsa-eur/pull/3615), [#3632](https://github.com/MLHaoChang/pypsa-eur/pull/3632) | 25 | reviews of #3615 and #3632; all three land in one batch; then exports and the load flow page | WAIT: builder at work | drive #3615, then the next slice |
| [76](../../.scratch/integrated-tool-2026-12-31/issues/76-library-wrong-and-outdated-values-corrected.md) | Library: wrong and outdated values corrected | claude | `xZdT9vfc` | [#3604](https://github.com/MLHaoChang/pypsa-eur/pull/3604), [#3605](https://github.com/MLHaoChang/pypsa-eur/pull/3605), [#3627](https://github.com/MLHaoChang/pypsa-eur/pull/3627) | - | the new values themselves: old and new table with the effect on ten templates, then the owner | WAIT: builder at work | drive the three PRs; the values need the private repository |
| [83](../../.scratch/integrated-tool-2026-12-31/issues/83-planned-stops-and-restarts-of-process-units-count.md) | Planned stops and restarts of process units count | claude | `JjYn3nW2` | [#3625](https://github.com/MLHaoChang/pypsa-eur/pull/3625) | - | part 1b: planned stops in the plan; part 2: restart time after a failure | WAIT: builder at work; "waits for a machine" is out of date | drive #3625, then 1b and 2 |
| [87](../../.scratch/integrated-tool-2026-12-31/issues/87-needs-from-arrivals-and-calls.md) | Needs made from arrivals, calls and counts | claude | `DEjDwVqP` | [#3622](https://github.com/MLHaoChang/pypsa-eur/pull/3622), [#3626](https://github.com/MLHaoChang/pypsa-eur/pull/3626) | - | reviews | WAIT: builder at work | drive both PRs, #3622 first |

## APPROVED (1)

| No. | Task | Platform | Who | Change | Waits for | Still to do | Codex | If it is handed on |
|---|---|---|---|---|---|---|---|---|
| [11](../../.scratch/integrated-tool-2026-12-31/issues/11-shape-branch.md) | Shape: branch | claude | `dZnKQeaV` | [#3613](https://github.com/MLHaoChang/pypsa-eur/pull/3613) | 09 | join #3608, renew what the join touches, then a batch | WAIT: approved; one join left | join #3608, then merge |

## AWAITING_CI (1)

| No. | Task | Platform | Who | Change | Waits for | Still to do | Codex | If it is handed on |
|---|---|---|---|---|---|---|---|---|
| [04](../../.scratch/integrated-tool-2026-12-31/issues/04-shape-unit.md) | Shape: unit | claude | `dZnKQeaV` | [#3607](https://github.com/MLHaoChang/pypsa-eur/pull/3607) | - | - | WAIT: in batch 87, nobody pushes to it | nothing, if the batch lands |

## AWAITING_MERGE (1)

| No. | Task | Platform | Who | Change | Waits for | Still to do | Codex | If it is handed on |
|---|---|---|---|---|---|---|---|---|
| [05](../../.scratch/integrated-tool-2026-12-31/issues/05-shape-years-growth-and-judged-years.md) | Shape: years, growth and judged years | claude | `FysThY9J` | [#3608](https://github.com/MLHaoChang/pypsa-eur/pull/3608) | - | planned for batch 88 | WAIT: approved, planned for batch 88 | merge it with batch 88 |

## MERGED (1)

| No. | Task | Platform | Who | Change | Waits for | Still to do | Codex | If it is handed on |
|---|---|---|---|---|---|---|---|---|
| [01](../../.scratch/integrated-tool-2026-12-31/issues/01-plan-specs-function-list-and-owner-decisions-on-master.md) | Plan, specs, function list and owner decisions on master | claude | `EycvVWxS` | [#3597](https://github.com/MLHaoChang/pypsa-eur/pull/3597) | - | - | WAIT: finished | nothing to do |

## BLOCKED (58)

| No. | Task | Platform | Who | Change | Waits for | Still to do | Codex | If it is handed on |
|---|---|---|---|---|---|---|---|---|
| [12](../../.scratch/integrated-tool-2026-12-31/issues/12-shape-one-result-record.md) | Shape: one result record | claude | `FysThY9J` | - | 05, 10 | everything; also after issue 37 slice 3 and issue 39 PR 1 | WAIT: waits for 05 and 10 | free to take after 05 and 10 |
| [16](../../.scratch/integrated-tool-2026-12-31/issues/16-every-engine-input-has-a-screen-texts-in-one-place.md) | Every engine input has a screen; texts in one place | none | - | - | 13 | everything | WAIT: waits for 13 | free to take when they are live |
| [18](../../.scratch/integrated-tool-2026-12-31/issues/18-diagram-and-map-as-two-views-of-one-site.md) | Diagram and Map as two views of one site | none | - | - | 04, 07, 14, 17 | everything | WAIT: waits for 04, 07, 14, 17 | free to take when they are live |
| [19](../../.scratch/integrated-tool-2026-12-31/issues/19-site-plan-and-3d-move-units-change-the-site-area.md) | Site plan and 3D, move units, change the site area | none | - | - | 18 | everything | WAIT: waits for 18 | free to take when they are live |
| [20](../../.scratch/integrated-tool-2026-12-31/issues/20-the-unit-s-card-with-its-values-and-time-series.md) | The unit's card with its values and time series | none | - | - | 18, 09 | everything | WAIT: waits for 18, 09 | free to take when they are live |
| [21](../../.scratch/integrated-tool-2026-12-31/issues/21-own-3d-models-clear-view-cables-in-the-plan.md) | Own 3D models, clear view, cables in the plan | none | - | - | 19, 29 | everything | WAIT: waits for 19, 29 | free to take when they are live |
| [22](../../.scratch/integrated-tool-2026-12-31/issues/22-space-of-each-unit-shown-and-editable.md) | Space of each unit shown and editable | none | - | - | 19, 06 | everything | WAIT: waits for 19, 06 | free to take when they are live |
| [23](../../.scratch/integrated-tool-2026-12-31/issues/23-assistant-what-page-you-are-on-step-and-page-list.md) | Assistant: what page you are on, step and page list | none | - | - | 04, 14 | everything | WAIT: waits for 04, 14 | free to take when they are live |
| [24](../../.scratch/integrated-tool-2026-12-31/issues/24-assistant-new-panel-with-all-23-functions-of-today.md) | Assistant: new panel with all 23 functions of today | none | - | - | 23 | everything | WAIT: waits for 23 | free to take when they are live |
| [28](../../.scratch/integrated-tool-2026-12-31/issues/28-study-chain-for-every-template.md) | Study chain for every template | none | - | - | 25, 29 | everything | WAIT: waits for 25, 29 | free to take when they are live |
| [29](../../.scratch/integrated-tool-2026-12-31/issues/29-reliability-base.md) | Reliability base | none | - | - | 03, 07, 08 | everything; also holds E4-23 (losses of the site network) | WAIT: waits for 07, 08 and the reliability changes | after #3497 and 07, 08 |
| [30](../../.scratch/integrated-tool-2026-12-31/issues/30-search-goal-prices-and-least-cost-for-every-site.md) | Search: goal, prices and least cost for every site | none | - | - | 29, 25 | everything | WAIT: waits for 29, 25 | free to take when they are live |
| [31](../../.scratch/integrated-tool-2026-12-31/issues/31-the-assistant-sets-the-goal-starts-and-stops-the-run.md) | The assistant sets the goal, starts and stops the run | none | - | - | 81, 23 | everything | WAIT: waits for 81, 23 | free to take when they are live |
| [32](../../.scratch/integrated-tool-2026-12-31/issues/32-what-a-stricter-goal-costs-on-request.md) | What a stricter goal costs, on request | none | - | - | 81 | everything | WAIT: waits for 81 | free to take when they are live |
| [35](../../.scratch/integrated-tool-2026-12-31/issues/35-existing-equipment-on-offer-in-the-search.md) | Existing equipment on offer in the search | none | - | - | 34, 33 | everything | WAIT: waits for 34, 33 | free to take when they are live |
| [36](../../.scratch/integrated-tool-2026-12-31/issues/36-any-energy-type-needed-or-produced-with-its-own-goal.md) | Any energy type, needed or produced, with its own goal | none | - | - | 25, 30 | everything | WAIT: waits for 25, 30 | free to take when they are live |
| [37](../../.scratch/integrated-tool-2026-12-31/issues/37-scenarios-that-store-only-differences-compare-more-than-two.md) | Scenarios that store only differences; compare more than two | none | - | - | 11, 12 | everything | WAIT: waits for 11, 12 | free to take when they are live |
| [38](../../.scratch/integrated-tool-2026-12-31/issues/38-every-year-is-solved-for-the-investment-case.md) | Every year is solved for the investment case | none | - | - | 03, 33, 34 | everything | WAIT: waits for 03, 33, 34 | free to take when they are live |
| [39](../../.scratch/integrated-tool-2026-12-31/issues/39-one-money-result-lifetime-and-investor-view.md) | One money result, lifetime and investor view | none | - | - | 38 | everything | WAIT: waits for 38 | free to take when they are live |
| [41](../../.scratch/integrated-tool-2026-12-31/issues/41-site-area-in-the-search-and-in-the-verdict.md) | Site area in the search and in the verdict | none | - | - | 40, 81 | everything | WAIT: waits for 40, 81 | free to take when they are live |
| [43](../../.scratch/integrated-tool-2026-12-31/issues/43-project-pages-scenarios-versions-calculations-files-people.md) | Project pages: scenarios, versions, calculations, files, people | none | - | - | 14, 37 | everything | WAIT: waits for 14, 37 | free to take when they are live |
| [44](../../.scratch/integrated-tool-2026-12-31/issues/44-settings-help-sign-in-and-desktop-app.md) | Settings, help, sign-in and desktop app | none | - | - | 14 | everything | WAIT: waits for 14 | free to take when they are live |
| [48](../../.scratch/integrated-tool-2026-12-31/issues/48-guided-steps-7-and-8-what-may-be-built-prices.md) | Guided steps 7 and 8: what may be built, prices | none | - | - | 46, 40, 22 | everything | WAIT: waits for 46, 40, 22 | free to take when they are live |
| [50](../../.scratch/integrated-tool-2026-12-31/issues/50-guided-steps-9-and-10-goal-outages-maintenance.md) | Guided steps 9 and 10: goal, outages, maintenance | none | - | - | 14, 29 | everything | WAIT: waits for 14, 29 | free to take when they are live |
| [51](../../.scratch/integrated-tool-2026-12-31/issues/51-guided-steps-11-to-13-technical-limits-co2-money.md) | Guided steps 11 to 13: technical limits, CO2, money | none | - | - | 50, 39 | everything | WAIT: waits for 50, 39 | free to take when they are live |
| [52](../../.scratch/integrated-tool-2026-12-31/issues/52-guided-step-14-check-and-calculate.md) | Guided step 14: check and calculate | none | - | - | 50, 81 | everything | WAIT: waits for 50, 81 | free to take when they are live |
| [53](../../.scratch/integrated-tool-2026-12-31/issues/53-result-page-answer-site-and-need.md) | Result page: answer, site and need | none | - | - | 20, 81, 12 | everything | WAIT: waits for 20, 81, 12 | free to take when they are live |
| [54](../../.scratch/integrated-tool-2026-12-31/issues/54-all-results-equipment-and-energy.md) | All results: equipment and energy | none | - | - | 53 | everything | WAIT: waits for 53 | free to take when they are live |
| [55](../../.scratch/integrated-tool-2026-12-31/issues/55-all-results-reliability-and-failures.md) | All results: reliability and failures | none | - | - | 53 | everything | WAIT: waits for 53 | free to take when they are live |
| [56](../../.scratch/integrated-tool-2026-12-31/issues/56-all-results-grid-checks.md) | All results: grid checks | none | - | - | 53 | everything | WAIT: waits for 53 | free to take when they are live |
| [57](../../.scratch/integrated-tool-2026-12-31/issues/57-all-results-money.md) | All results: money | none | - | - | 53, 39 | everything | WAIT: waits for 53, 39 | free to take when they are live |
| [60](../../.scratch/integrated-tool-2026-12-31/issues/60-expert-diagram-tree-and-properties.md) | Expert: diagram, tree and properties | none | - | - | 14, 20 | everything | WAIT: waits for 14, 20 | free to take when they are live |
| [61](../../.scratch/integrated-tool-2026-12-31/issues/61-expert-inputs.md) | Expert: inputs | none | - | - | 60, 47 | everything | WAIT: waits for 60, 47 | free to take when they are live |
| [62](../../.scratch/integrated-tool-2026-12-31/issues/62-expert-goals-limits-co2-money.md) | Expert: goals, limits, CO2, money | none | - | - | 60, 51 | everything | WAIT: waits for 60, 51 | free to take when they are live |
| [63](../../.scratch/integrated-tool-2026-12-31/issues/63-expert-studies-and-calculate.md) | Expert: studies and Calculate | none | - | - | 60, 52 | everything | WAIT: waits for 60, 52 | free to take when they are live |
| [64](../../.scratch/integrated-tool-2026-12-31/issues/64-expert-results.md) | Expert: results | none | - | - | 60, 53 | everything | WAIT: waits for 60, 53 | free to take when they are live |
| [65](../../.scratch/integrated-tool-2026-12-31/issues/65-expert-planning-to-dynamics.md) | Expert: planning to dynamics | none | - | - | 63 | everything | WAIT: waits for 63 | free to take when they are live |
| [66](../../.scratch/integrated-tool-2026-12-31/issues/66-explain-this-result-and-how-do-i-reach-the-goal.md) | Explain this result, and how do I reach the goal? | none | - | - | 24, 31, 53 | everything | WAIT: waits for 24, 31, 53 | free to take when they are live |
| [67](../../.scratch/integrated-tool-2026-12-31/issues/67-start-from-a-brief.md) | Start from a brief | none | - | - | 24, 49 | everything | WAIT: waits for 24, 49 | free to take when they are live |
| [68](../../.scratch/integrated-tool-2026-12-31/issues/68-a-second-look-at-the-finished-study.md) | A second look at the finished study | none | - | - | 58, 66 | everything | WAIT: waits for 58, 66 | free to take when they are live |
| [69](../../.scratch/integrated-tool-2026-12-31/issues/69-new-template-port-with-shore-power-and-e-methanol.md) | New template: Port with shore power and e-methanol | none | - | - | 27, 33, 34, 36 | everything | WAIT: waits for 27, 33, 34, 36 | free to take when they are live |
| [71](../../.scratch/integrated-tool-2026-12-31/issues/71-new-template-truck-charging.md) | New template: Truck charging | none | - | - | 27, 33, 34, 36 | everything | WAIT: waits for 27, 33, 34, 36 | free to take when they are live |
| [72](../../.scratch/integrated-tool-2026-12-31/issues/72-proof-every-template-from-start-to-report-in-both-modes.md) | Proof: every template from start to report in both modes | none | - | - | 48, 52, 58, 64, 39, 41 | everything | WAIT: waits for 48, 52, 58, 64, 39, 41 | free to take when they are live |
| [73](../../.scratch/integrated-tool-2026-12-31/issues/73-proof-blank-project-imported-model-workbook-diagram-desktop.md) | Proof: blank project, imported model, workbook, diagram, desktop | none | - | - | 72, 49 | everything | WAIT: waits for 72, 49 | free to take when they are live |
| [74](../../.scratch/integrated-tool-2026-12-31/issues/74-proof-the-whole-job-by-chat-only.md) | Proof: the whole job by chat only | none | - | - | 72, 66 | everything | WAIT: waits for 72, 66 | free to take when they are live |
| [75](../../.scratch/integrated-tool-2026-12-31/issues/75-comparison-with-outside-tools-and-published-cases.md) | Comparison with outside tools and published cases | none | - | - | 72 | everything | WAIT: waits for 72 | free to take when they are live |
| [79](../../.scratch/integrated-tool-2026-12-31/issues/79-the-assistant-in-the-library.md) | The assistant in the library | none | - | - | 24, 78 | everything | WAIT: waits for 24, 78 | free to take when they are live |
| [81](../../.scratch/integrated-tool-2026-12-31/issues/81-search-grid-checks-strategy-and-one-result-for-every-site.md) | Search: grid checks, strategy and one result for every site | none | - | - | 30, 80 | everything | WAIT: waits for 30, 80 | free to take when they are live |
| [82](../../.scratch/integrated-tool-2026-12-31/issues/82-fuel-on-site-and-the-next-delivery-count.md) | Fuel on site and the next delivery count | claude | `zD1vRTvW` | `claude/fuel-tank-runs-empty-join`, `claude/fuel-tank-in-simulation` | #3324, #3352, #3594 | everything; #3324 (approved) and #3594 (no review yet) must be live first | WAIT: "Ready" was wrong: two of its three bases are still open | free to take when #3324 and #3594 are live |
| [86](../../.scratch/integrated-tool-2026-12-31/issues/86-cooling-that-stops-in-a-transfer.md) | Cooling that stops in a transfer | none | - | - | 02 | plan first (free to write), code after fault 5 of 02 and #3594 | WAIT: same file as 02 and #3594 | the plan can be written at once |
| [95](../../.scratch/integrated-tool-2026-12-31/issues/95-stage-by-stage-every-yearly-limit-and-goal-works.md) | Stage by stage: every yearly limit and goal works | none | - | - | 93, 03, 25 | everything | WAIT: waits for 93, 03, 25 | free to take when they are live |
| [96](../../.scratch/integrated-tool-2026-12-31/issues/96-with-a-look-ahead-limits-n-1-and-running-without-the-grid.md) | With a look ahead: limits, N-1 and running without the grid | none | - | - | 95 | everything | WAIT: waits for 95 | free to take when they are live |
| [97](../../.scratch/integrated-tool-2026-12-31/issues/97-the-reliability-loop-and-the-sizing-loop-follow-the-way.md) | The reliability loop and the sizing loop follow the way | none | - | - | 95, 29 | everything | WAIT: waits for 95, 29 | free to take when they are live |
| [98](../../.scratch/integrated-tool-2026-12-31/issues/98-load-flow-after-a-stage-by-stage-plan.md) | Load flow after a stage-by-stage plan | none | - | - | 26 | everything | WAIT: waits for 26 | free to take when they are live |
| [99](../../.scratch/integrated-tool-2026-12-31/issues/99-the-integrated-design-plans-in-each-of-the-three-ways.md) | The integrated design plans in each of the three ways | none | - | - | 30, 97 | everything | WAIT: waits for 30, 97 | free to take when they are live |
| [100](../../.scratch/integrated-tool-2026-12-31/issues/100-the-result-says-how-the-years-were-planned.md) | The result says how the years were planned, and no figure is missing | none | - | - | 93 | everything | WAIT: waits for 93 | free to take when they are live |
| [110](../../.scratch/integrated-tool-2026-12-31/issues/110-pages-the-scenario-table-also-as-scenario-calculate-all.md) | Pages: the scenario table, "also as scenario", calculate all | none CX-041-r1 | - | - | 14, 43, 105, 107, 109 | everything; also after 14, 43, 105, 107, 109 | WAIT: design approved; waits for the shared parts (task 13) and its engine part | after the yes and its blockers |
| [111](../../.scratch/integrated-tool-2026-12-31/issues/111-the-assistant-makes-calculates-and-compares-scenarios.md) | The assistant makes, calculates and compares scenarios | none | - | - | 23, 24, 105, 107, 109 | everything | WAIT: waits for 23, 24, 105, 107, 109 | free to take when they are live |

## Branches without a pull request, in work

| Branch | Version | Belongs to | What | Who |
|---|---|---|---|---|
| `claude/unit-trip-every-source` | ef0cc7ed76 | 02 | one source after another trips: written, one grid test still fails | `KrcsCAq3` |
| `claude/loops-judge-every-stage` | f20f38bccb | 25 | two tests that fail on purpose; code follows after #3317 and #3295 | `KKejDsvN` |
| `claude/task-25-one-path-plan` | f965ffb4b0 | 25 | the plan and a measuring script | `KKejDsvN` |
| `claude/elcc-small-assets-wip` | 1e9d0fe51e | #3304 | one commit with tests for #3304 | `hvoffYqe` |
| `claude/island-static-every-hour` | 24a0fbe789 | E9-01 part 3 | static island checks at every hour; its blocker #3216 is live since 29 December, so it can go on | `hvoffYqe` |
| `claude/switches-purchases-plan` | 8daeff4c36 | switches 5a | plan with the grid gatekeeper's conditions | `rQwSDUeG` |
| `claude/assistant-live-tests` | 384b82a751 | assistant test | spending limiter and questions for tests with a real model | `Qhez9caU` |
| `claude/gensets-fail-to-start-wip` | 105a1f757d | #3385 | failed starts, new model: counted on top of the outage rate | `Kis2Nu95` |
| `claude/losses-in-outage-simulation-wip` | 36460498a4 | #3404 | losses in the outage simulation, joined with #3485 and #3331 | `Kis2Nu95` |
| `claude/time-limited-solves` | c1fc65fec2 | E8-10 | solves with a time limit; its old blocker needs a check | `Kis2Nu95` |
| `claude/campus-joint-decides` | 8f51ad08c6 | campus | the joint choice decides; its blocker #3216 is live since 29 December, so it can go on | `Kis2Nu95` |
| `claude/campus-joint-default` | f74596b84a | campus | the joint choice by default, after the one above | `Kis2Nu95` |

Open pull requests: `PRS.md`. Who may change which file: `FILE-OWNERS.md`. What to start first: `FIRST-WAVE.md`.
