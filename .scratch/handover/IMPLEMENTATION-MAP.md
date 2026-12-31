<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# What exists, what is on its way, what is missing

Snapshot: 31 December 2026, about 08:10Z, master 20b89ef806e2, 90 open pull requests, tasks 1 to 112.

**How to read it.** `B/` = `pypsa-gui/backend/`, `S/` = `pypsa-gui/backend/services/`, `R/` = `pypsa-gui/backend/routers/`, `F/` = `pypsa-gui/frontend/src/`, `G/` = `gridspine/`. Every file named under "On master" was checked to exist there. "Task n" is `../integrated-tool-2026-12-31/issues/n-*.md` on this branch. "Issue n" is `.scratch/integrated-design/issues/n-*.md` on branch `claude/reliability-network-spec` (master holds other files under some of the same numbers). What a pull request does was taken from its title and its files, not read line by line. All 505 functions of today's app, one by one, with their place in the new design: `../one-template-2026-12-30/functions.tsv`.

"Reuse" names the one place that already does a thing. A second one beside it is refused in review.

## The biggest gaps

1. **No run can end as "Validated".** The integrated design always stores "not validated" (`S/integrated_design/engine.py:608`). Issues 07 to 09 change that (tasks 29 and 81).
2. **Sites that grow in stages can't use the integrated design** (`S/integrated_design/engine.py:633`), although most templates are staged. Task 30 (issue 39).
3. **Outages are drawn without a load flow.** A line that would be overloaded after an outage is not seen in the reliability figures. Task 29 (issue 02, `reliability-network`).
4. **No product goal in the integrated design:** hydrogen, ammonia and concentrate are refused; only electricity is judged (`not_judged` in the same file). Tasks 36, 80, 81.
5. **The new design isn't built.** Every page task (13 to 16, 42 to 65, 103, 110) waits for the owner's yes.
6. **The three ways to plan years** work in few engines; the sizing loop ignores the choice. Tasks 93 to 100, table in `../integrated-tool-2026-12-31/solve-years.md`.

## 1. Projects and scenarios

| | |
|---|---|
| On master | Create from template, import, open, share, lock, copy, delete: `R/projects.py`, `S/project_registry.py`, `S/project_acl.py`. Snapshots: `R/snapshots.py`. Undo: `S/undo_service.py`, `S/network_undo.py`. Queue: `R/solve_queue.py`, `S/solve_queue.py` (one run at a time by default). A scenario is a full copy with a parent. Fixed set of three futures for data centres: `R/scenario_bundle.py`, `S/study_chain/bundle.py`. Compare two projects: `R/compare.py`, `S/compare/`. Pages: `F/pages/ProjectsHomePage.tsx`, `F/pages/ScenariosPanel.tsx`, `F/pages/CompareView.tsx` |
| Only in open PRs | #3613 (shape: branch, what differs from the parent), #3447 (an edit made during a run is not overwritten) |
| Planned | 11, 37 (store only differences), 43 (pages), 104 to 112 (scenario table, calculate all, compare all); details in `../integrated-tool-2026-12-31/scenarios-together.md` |
| Gaps | A change of the parent doesn't reach its children. No memory check before a run. Plans, studies and loops of the open project are outside the queue |
| Reuse | `S/solve_queue.py` (never a second queue), `S/project_write_gate.py` and `S/project_locks.py` for every write, `S/out_of_date.py`, `S/study/forks.py` |
| Conflicts | `R/projects.py`, `R/compare.py` (20 open PRs), `S/solve_queue.py` (4) |

## 2. Guided and Expert

| | |
|---|---|
| On master | One engine, two ways to it (ADR `pypsa-gui/docs/adr/0004-one-investment-engine-guided-mode-compiles-onto-it.md`). Steps and readiness: `S/flow_service.py`, `S/flow_sections.py`, `F/layout/flowSections.ts`. Site pages: `F/pages/hubDesign/`. Decision path: `F/pages/decision/`. Expert: `F/layout/PropertiesPanel.tsx`, `F/pages/TopologyCanvas.tsx`, `F/pages/SolverSettings.tsx`. Which field is shown to whom: `S/asset_schema/fields.py`, `S/asset_schema/catalogue.py` |
| Only in open PRs | #3619 (assistant settings), wording in several engine PRs |
| Planned | 13 to 16 (frame and shared parts), 42 to 52 (Guided), 60 to 65 (Expert), 103 (Calculation settings). Orders per page: `../integrated-tool-2026-12-31/orders/` |
| Gaps | Some engine inputs have no screen (task 16 lists them) |
| Reuse | `S/asset_schema/` for labels, units and ranges; `F/plainNames.ts`; `F/components/PageKit.tsx`; `F/index.css` for colours and type |
| Conflicts | **Don't polish a page that will be replaced**, except for a wrong figure. A new page replaces the old one in the same PR |

## 3. Least-cost plan and running

| | |
|---|---|
| On master | `S/solver_service.py` (`run_simulation`, `plan_uc`), rules in `S/solver/`: on and off with real run times, N-1 in the plan, reserves, ramps, CO2, investment limit (`capex_budget.py`), firm power, carbon-free share, island operation (`island.py`), fuel store for the island (`island_fuel.py`), fixed sizes. Check before a run: `S/validation_service.py` (`validate_for_run`). Routes: `R/simulation.py` |
| Only in open PRs | #3416 (process units with real starts and stops), #3602 (steps longer or shorter than an hour), #3301 (a load named like a bus), #3315 and #3327 (monthly demand charge) |
| Being built, no PR yet | Task 85 (full year by default), task 93 with 101 (waits for a machine), issue 49 (frequency after a loss in the off-grid plan), a stop for long quadratic solves |
| Planned | 25 (one path for all templates), 40 (site area as a soft limit), 90 |
| Reuse | `S/solver/solve_rules.py` (which solve allows what), `S/time_aggregation_service.py`, `S/study_solve.py` (which solved network a study reads), `S/period_utils.py` |
| Conflicts | `S/solver_service.py` (22 open PRs), `S/solver/solve_rules.py` (20), `S/validation_service.py` (22), `S/flow_service.py` (22) |

## 4. Several years

| | |
|---|---|
| On master | All years together and stage by stage: `S/solver_service.py`, `S/solver/myopic.py`. Growth: `S/solver/load_growth.py`. Building years: `S/vintage_service.py`. Which years a unit stands: `S/period_utils.py` (`in_service`, `years_for_period`) |
| Only in open PRs | #3608 (shape: years, growth, judged years), #3601 then #3615 (load flow for each stage), #3383 and #3455 (campus study by years of service) |
| Planned | 33 (hardest year of a stage), 34 and 35 (retire, replace, convert), 38 (every year solved for the money), 93 to 100 |
| Gaps | The full table of what works with which way: `../integrated-tool-2026-12-31/solve-years.md`. Loops judge the average of all stages, not the worst (issue 53, after #3317) |
| Reuse | `S/period_utils.py`, `S/year_basis.py`, `S/finance/money_year.py` |
| Conflicts | Anything about stages touches #3601, #3608, #3383 |

## 5. Process sites (hydrogen, ammonia, mining, heat)

| | |
|---|---|
| On master | Products and what is not delivered: `S/process_products.py`, `S/adequacy/product_system.py`, `S/adequacy/product_reliability.py` (does the site deliver its share of the year). Heat levels: `S/process_heat.py`. Rules: `S/process_template_rules.py`. Process view: `S/results/process_view.py` |
| Only in open PRs | #3416, #3622 (need made from arrivals and counts, task 87) |
| Being built | 80 (concentrator: several users with a goal each), 83 (planned stops), 84 with 89 |
| Planned | 36 (any energy type with its own goal), 87 second part, 90 (electrolyser and synthesis as real machines) |
| Gaps | Start and restart times count only in screens. Missed hydrogen is priced like electricity (84) |
| Reuse | `S/adequacy/product_system.py` (`read_system`) for every product, `S/process_products.py` (`is_product_bus`) |
| Conflicts | 80, 83, 84 all read `product_system.py`: one after the other |

## 6. Networks and load flow

| | |
|---|---|
| On master | Load flow after a plan: `S/ac_pf_service.py` (`run_ac_pf_stage`). Campus study with cables, transformers, taps, short circuit and hours: `G/drivers/campus_study.py`, `G/static/campus_*.py`; app side `S/campus_electrical_service.py`, `R/campus_electrical.py`. Transmission study: `G/drivers/study.py`, `R/gridspine.py`. Switches: `G/schema/switches.py`, `G/static/switches.py`. Lengths: `S/network_lengths.py` |
| Only in open PRs | #3224 then #3256, #3272, #3336 (switchgear), #3238 (motors in fault levels), #3306 (reactive limits), #3383, #3601, #3606, #3617, #3547 (sections of a switchboard) |
| Planned | 7 (shape: connection), 26 (load flow for every stage), 27 (larger sites), 98 |
| Gaps | Switching after an outage is planned, not counted (`reliability-network` 03) |
| Reuse | `G/schema/network.py`, `G/schema/transformer.py`, `G/static/loadflow.py`, `G/producers/campus.py`. Never a second load flow |
| Conflicts | **`S/campus_electrical_service.py` (28 open PRs)**, `G/drivers/campus_study.py` (21), `G/producers/campus.py` (15): one owner at a time |

## 7. Grid rules

| | |
|---|---|
| On master | Grid codes and profiles: `G/templates/grid_codes.py` with `G/templates/data/grid_codes.yaml`, `S/campus_grid_code_service.py`. Compliance: `G/static/campus_compliance.py`, catalogue and evidence `S/grid_compliance/`, `R/grid_compliance.py`. Harmonics, flicker, strength, voltage stability, ride-through, unbalance: modules in `G/static/`. Readiness: `S/adequacy/grid_readiness.py` |
| Only in open PRs | #3269 (generating plants aren't judged by the rule for demand sites), #3273, #3276 (relay side), #3392, #3296, #3604 |
| Planned | 51, 56, 59 (files for the grid operator), 81 (checks for every site in the integrated run) |
| Gaps | In the integrated design six subjects are only screened and don't decide: voltage stability, torsional interaction, strength, harmonics, voltage dips, restart (`SCREENS` in `S/integrated_design/grid_checks.py`) |
| Reuse | `G/templates/grid_codes.py`, `S/grid_code_setting.py`, `S/grid_compliance/sources.py` |
| Conflicts | `S/adequacy/grid_readiness.py` (30 open PRs) |

## 8. Reliability

| | |
|---|---|
| On master | Simulation of random outages: `S/adequacy/mc.py`, `S/adequacy/mc_loop_runner.py`. Closed form: `S/adequacy/copt.py`. Study: `S/adequacy/eh_study.py`, `S/adequacy/eh_stages.py`, start `S/adequacy/eh_study_runner.py`. Loops: `S/adequacy/coupling_loop_runner.py`, `S/adequacy/margin_loop_runner.py`, `S/adequacy/sizing_loop_runner.py`. Common causes, maintenance, batteries' help, failure ranges: `common_cause.py`, `maintenance.py`, `battery_relief.py`, `assumed_ranges.py` there. Goal: `S/integrated_design/goal.py` |
| Only in open PRs | #3295 (sourced failure data; first in the queue), then #3314, #3328, #3331, #3343 (count of interruptions), #3473, #3497, #3508, #3317, #3390, #3437, #3385 with #3404 (starts that fail, losses), #3276, #3301, #3304, #3324, #3279, #3391, #3401, #3430, #3170, #3157, #3335 |
| Planned | 29, 82 (fuel and next delivery), 86, 88 (order of switching off) |
| Gaps | No load flow in the outages. The number of interruptions and their length can't be a goal yet |
| Reuse | `S/adequacy/mc.py` for every simulation, `S/adequacy/engine_revision.py` (a new number for each change of figures; the merge lead gives it), `S/adequacy/assumed_ranges.py`, `S/adequacy/demand.py` |
| Conflicts | **The whole folder `S/adequacy/` lands in one queue.** `eh_study.py` has 30 open PRs, `mc.py` and `mc_loop_runner.py` 29 each. Start nothing here outside the queue |

## 9. Money

| | |
|---|---|
| On master | Investment case: `S/results/finance_case.py` (`build_finance_case`, the one place that turns a network into its input) and `S/finance/engine.py` (`run_case`), start `S/finance/investment_case_runner.py`. Tax rules for the United States, Canada, Germany and the Netherlands: `S/finance/packs/`. Tariffs and contracts: `S/commercial/`. Costs in the results: `S/results/cost_breakdown.py`, `S/cost_totals.py`. Sensitivities: `S/ic_sensitivity.py` |
| Only in open PRs | #3560 (ageing of solar and wind; being reworked because it slows sensitivities), #3231 (only the added size is charged), #3315, #3327, #3620 (United States) |
| Planned | 38, 39, 57, 84, 91, 92 (second and third part) |
| Gaps | The integrated design doesn't start the investment case; the two results stand side by side |
| Reuse | `S/finance/money_year.py`, `S/asset_schema/access.py` (`upfront_per_unit`), `S/commercial/tariff_engine.py` (`rate`), `S/finance/replacements.py` |
| Conflicts | `S/results/finance_case.py` (21 open PRs) |

## 10. Control and dynamics

| | |
|---|---|
| On master | Proposed control per converter: `S/control_strategy.py`, `G/static/control_strategy.py`. Island frequency: `G/static/frequency.py`, `S/campus_island_verdict.py`. Tuning: `S/campus_island_tuning.py`. Hand-over to PSS/E, PowerFactory and EMT tools: `G/handoff/`. Reading their results back: `G/readback/`. Playback of an EMT record: `S/emt_playback.py` |
| Only in open PRs | #3296, #3439 (loss of a board section), #3448 (event cases in the PSS/E packs), #3408 |
| Being built | Issue 49 |
| Planned | 65 (planning to dynamics), 59 |
| Gaps | The app doesn't run dynamic simulations itself; it prepares cases and judges what comes back. The control strategy isn't part of the integrated result |
| Reuse | `G/static/frequency.py`, `G/handoff/dyr_writer.py`, `S/control_settings.py` |
| Conflicts | `G/static/frequency.py`: #3296, #3439, issue 49 |

## 11. Libraries

| | |
|---|---|
| On master | `S/library/`, `R/library.py`, `R/library_references.py`. Default costs: `S/library/defaults_pack/`. Reference data: `S/library/reference_data/`. Network equipment: `G/templates/data/campus_assets.yaml`. Failure data: `S/adequacy/assumed_ranges.py`. Source of each value: `S/source_ledger.py`, `S/provenance_graph/`. Profiles: `S/profile_gen/` |
| Only in open PRs | #3604, #3605, #3295 (failure data) |
| Being built | 76 and 77 (values by region and year), 89 |
| Planned | 78 (pages), 79 (assistant), 92 second part. Reviewed values: `../library-review-2026-12-31/matrix.tsv` |
| Gaps | Values by region and prices over the years aren't in the app yet. **Some collected values may not be published**; they are kept privately |
| Reuse | `S/library/series_store.py`, `S/library/defaults_pack/loader.py`, `S/source_ledger.py` |
| Conflicts | A new value in the default costs moves results of all templates: before and after for all ten, to the owner before it goes live |

## 12. Templates and example sites

| | |
|---|---|
| On master | Built by `B/project_templates/eh_templates.py`, `eh_staged_hubs.py`, `eh_ammonia.py`, `eh_concentrator.py`, `eh_ipp.py`, `eh_site.py` there. In the app: data centre, hydrogen hub and island microgrid (one year and staged), ammonia, concentrator, wind and solar with battery, and your own site; list in `R/projects.py`. Names: `S/template_display_names.py` |
| Only in open PRs | #3600 (a real place for each), #3618 (measuring script), #3186, #3295, #3416, #3231, #3335 |
| Planned | 25 (one path; pairs merge into one template), 28, 69 to 71 (port, industrial plant, truck charging: **data only, after 25 and 36**), 92 |
| Reuse | `B/project_templates/_build.py`; `S/site_facts.py` (what a site is, never by the template's name) |
| Conflicts | Built templates are files: after a change run `python smoke/template_parity_fixture.py` in `B/`. Two PRs that rebuild templates can't land together |

## 13. Map, site plan, 3D

| | |
|---|---|
| On master | Map: `F/pages/MapCanvas.tsx`, `S/map_layout_service.py`. Diagram: `F/pages/TopologyCanvas.tsx`. Site in 3D: `F/site3d/`, `S/site_scene/`, `R/site_scene.py`, with exchange of Blender files. Boundary and units: `S/site_service.py`. Surroundings: `S/site_context.py` |
| Only in open PRs | #3600 (example sites) |
| Finished on a branch, no PR | Task 06 (space of one unit per kind) |
| Planned | 17 to 22, 40, 41. Specification: `../map-3d-2026-12-30/spec.md` |
| Gaps | Area is shown, not yet a limit. Most units are simple blocks. Two scales exist, for single buildings and for whole sites |
| Reuse | `F/site3d/footprints.ts`, `F/site3d/fit.ts`, `F/canvas/visuals.ts` |
| Conflicts | One owner for `F/site3d/` (map builder: 06, then 17) |

## 14. Results, reports, Excel

| | |
|---|---|
| On master | Results: `R/results.py`, `S/results/`, pages `F/pages/results/`. Report in Word and PDF: `S/reports/`, `R/reports.py`. Workbooks: `S/results_workbook/`, `S/excel_workbook.py`, `R/workbook.py`. Integrated design: `F/pages/results/IntegratedDesignTab.tsx`, chapter `S/reports/integrated_design_chapter.py` |
| Only in open PRs | #3157 (says what is left out), texts in most engine PRs |
| Planned | 12 (one result record), 53 to 59, 100, 109 |
| Gaps | Many result pages, no single answer first. No single record holds verdict, sizes, checks and money |
| Reuse | `S/results/headline_kpis.py`, `S/figure_words.py`, `S/reports/evidence.py`, `S/reports/number_audit.py`, `F/components/Kpi.tsx` |
| Conflicts | `R/results.py` (29 open PRs) |

## 15. Assistant

| | |
|---|---|
| On master | Contract: `B/harness/README.md` (read it first). Loop, approvals, cards: `B/harness/loop.py`, `approvals.py`, `edit_card.py` there. Tools: `B/harness/catalogue.py`, `B/harness/catalogue_tools/`, `S/chat_tools.py`. Models: `B/harness/providers/`. Voice, files, memory, outside agents: `R/dictation.py`, `S/upload_service.py`, `R/memory.py`, `R/mcp.py`. Page: `F/components/ChatPanel.tsx`, `F/components/AssistantDock.tsx` |
| Only in open PRs | #3612, #3619, small read tools in #3607, #3608, #3613 |
| Being built | A test with a real model (branch `claude/assistant-live-tests` once pushed) |
| Planned | 23, 24, 31, 66 to 68, 79, 111 |
| Gaps | One request carries the whole tool list and instructions (about 145,000 tokens), so each question is costly. It can't explain a result page by page yet |
| Reuse | A new tool is one file in `B/harness/catalogue_tools/`; a change goes through an edit card, never straight into the project. A route without a tool is listed in `S/not_via_chat.d/` |
| Conflicts | The tool list has a size limit and an inventory; regenerate it with its script, never by hand |

## 16. Tests, checks, release

| | |
|---|---|
| On master | Backend `B/tests/`, engine `tests/gridspine/`, frontend `*.test.tsx`, drivers `qa_*.py` with `B/tests/run_qa_drivers.py`. CI: `.github/workflows/test.yaml` (also nightly), `guards.yaml`, `codeql.yaml`. Desktop app: `.github/workflows/desktop-macos.yaml`, `B/desktop/`. Release: `.github/workflows/release.yaml` |
| Only in open PRs | #3598, #3603, #3609, #3611, #3614 (faster and steadier), #3556 (island against two outside tools) |
| Planned | 72 to 75 (proof of the whole, comparison with outside tools), clean-up of old code and tests after the new design |
| Gaps | Nightly journeys are red; the repair is proven after #3186 and #3416 |
| Reuse | `B/smoke/` and the existing fixtures; how to run everything: `VALIDATION.md` |
| Conflicts | A change to CI, gates or lock files needs the owner's approval of the exact version |

# The chain from input to one validated result

The owner's main idea (INTEGRATED-DESIGN-1): the user sets a goal; the app says how reliable the site is without anything new; it finds the least-cost additions that reach the goal within CO2 and other limits; it checks grid rules on exactly that design with its control; the answer is one validated result. For every template, with shared code.

| Step | Who does it on master | Hands over | Where it breaks today | Repaired by |
|---|---|---|---|---|
| 1. Inputs | `S/integrated_design/inputs.py` (`take`), a fixed copy of the saved project | `Taken`, with a source for each value | Needs, products and years are described in several places | 4, 5, 7 to 12 |
| 2. Goal | `S/integrated_design/goal.py`, one place for both modes | `Goal` | Only hours and energy without electricity. Interruptions and products are refused | 29, 36, 80, 81 |
| 3. May it run? | `refuse` in `S/integrated_design/engine.py`, `S/validation_service.py`, readiness in `S/flow_service.py` | Refusal with a name | Several lists of checks instead of one | 101, 102 |
| 4. Reliability without additions | `Judge.baseline`, with `S/integrated_design/reliability.py` and `S/adequacy/mc.py` | `Figure` with its range | No load flow in an outage; the study in `eh_study.py` has more effects than this run | 29 |
| 5. Least-cost additions | `S/integrated_design/candidates.py` (`offer`), `S/integrated_design/search.py` (`search`) | The chosen set of units | One year only. Existing units can't be replaced. A failed grid check doesn't change the choice. Area doesn't count | 30, 32, 35, 41 |
| 6. Running of that design | `S/integrated_design/normal_operation.py` (`dispatch`), the app's own plan with fixed sizes | Hourly running, cost of a year | Growth inside a stage isn't judged at its hardest year | 33 |
| 7. Grid checks on that design | `S/integrated_design/grid_checks.py` (`run`), the campus study on a model drafted from exactly these units | `Compliance` | Six subjects are only screened. The campus file typed by the user isn't read. A failed check is told, no more | 81, issue 47 |
| 8. Control strategy | `S/control_strategy.py`, separate from the run | nothing | Not part of the result | 81 |
| 9. One result | `C.Result` in `S/integrated_design/contracts.py`, stored by `S/integrated_design/store.py` | Page, report, assistant | Always "not validated". Money comes from a case the user starts separately | 81, 12, 39 |
| 10. Into the project | `S/integrated_design/take.py` (`of`, `put`), with undo | The project's own units | Written into the project, not as a layer; a scenario can't carry it apart | 9, 37 |
| 11. Out of date | `S/integrated_design/store.py` (fingerprints), `S/out_of_date.py` | A mark on the result | A new input must be added by hand in `inputs.py`; rule 10 of the plan asks for one test over all inputs | 12 |

**Two older chains run beside this one** and must not get new features of their own: the eight-stage chain for data centres (`S/study_chain/`, becomes the chain for every template in task 28) and the energy hub study (`S/adequacy/eh_study.py`, its effects move into the shared base in task 29).

# Files with only one owner at a time

Number of open pull requests that change the file (GitHub, 31 December, all pages; #3623 and #3624 not counted). Many PRs stand on others and carry their changes too, so the number of real authors is smaller. A new change here waits, or is built on the last PR of its queue. Shown from 19 on; every file with two or more, with the PR numbers: `map/files-by-pr.tsv`.

| File | Open PRs |
|---|---|
| `S/adequacy/eh_study.py` | 30 |
| `S/adequacy/grid_readiness.py` | 30 |
| `R/results.py` | 29 |
| `S/adequacy/mc.py` | 29 |
| `S/adequacy/mc_loop_runner.py` | 29 |
| `S/run_gates.py` | 29 |
| `S/campus_electrical_service.py` | 28 |
| `S/adequacy/mc_zonal.py` | 26 |
| `S/integrated_design/inputs.py` | 26 |
| `S/adequacy/link_supply.py` | 25 |
| `S/adequacy/eh_stages.py` | 24 |
| `S/adequacy/engine_revision.py` | 24 |
| `B/harness/catalogue_tools/campus_electrical.py` | 23 |
| `S/adequacy/coupling_loop_runner.py` | 23 |
| `S/adequacy/margin_loop_runner.py` | 23 |
| `S/adequacy/eh_review.py` | 22 |
| `S/flow_service.py` | 22 |
| `S/issue_titles.py` | 22 |
| `S/solver_service.py` | 22 |
| `S/validation_service.py` | 22 |
| `G/drivers/campus_study.py` | 21 |
| `B/models/schemas.py` | 21 |
| `S/campus_island_report.py` | 21 |
| `S/reports/evidence.py` | 21 |
| `S/results/finance_case.py` | 21 |
| `R/compare.py` | 20 |
| `S/flow_sections.py` | 20 |
| `S/solver/solve_rules.py` | 20 |
| `F/api/campusElectrical.ts` | 20 |
| `S/adequacy/copt.py` | 19 |
| `S/adequacy/critical_feeders.py` | 19 |
| `S/adequacy/range_certificate.py` | 19 |
| `F/pages/hubDesign/cards/ResultsCard.tsx` | 19 |

Order inside each queue: `../integrated-tool-2026-12-31/open-changes.md` and the newest lines of `../news/NEWS.md`.
