# Task board

Written by `tools/handover.py` on 31 December 2026, 07:56 UTC; don't edit by hand. 96 tasks: 1 live, 17 in work, 2 next up.

**Step** is the step of the order in `../integrated-tool-2026-12-31/plan.md` (1 first, 6 last). **Waits for** names the tasks that must be live first. A task's file says what to build, when it is done and who reviews it. Work that is not one of these tasks (about 70 changes on their way) is in `PRS.md`; findings that wait for a task are in `../integrated-tool-2026-12-31/open-changes.md` and in the `.scratch/` folders on master.

To change a stage: edit `data/state.json` (and `data/links.json` for a branch or PR), then run the script.

## Next up: nothing in the way, not started (2)

| No. | Task | Step | Stage | Waits for | Change | Note | Issue |
|---|---|---|---|---|---|---|---|
| 06 | Shape: space of one unit per kind | 2 | planned | - | - | next for the map builder | [file](../integrated-tool-2026-12-31/issues/06-shape-space-of-one-unit-per-kind.md) |
| 82 | Fuel on site and the next delivery count | 2 | planned | - | [#3324](https://github.com/MLHaoChang/pypsa-eur/pull/3324), [#3594](https://github.com/MLHaoChang/pypsa-eur/pull/3594) | starts when #3324 and #3594 are live (#3352 is) | [file](../integrated-tool-2026-12-31/issues/82-fuel-on-site-and-the-next-delivery-count.md) |

## Being built or reviewed: finish these first (17)

| No. | Task | Step | Stage | Waits for | Change | Note | Issue |
|---|---|---|---|---|---|---|---|
| 02 | The five faults that can show a false pass | 2 | building | - | [#3606](https://github.com/MLHaoChang/pypsa-eur/pull/3606) | five parts, one is #3606 | [file](../integrated-tool-2026-12-31/issues/02-the-five-faults-that-can-show-a-false-pass.md) |
| 03 | Open engine changes land | 2 | building | - | - | the open changes, see PRS.md | [file](../integrated-tool-2026-12-31/issues/03-open-engine-changes-land.md) |
| 04 | Shape: unit | 2 | review | - | [#3607](https://github.com/MLHaoChang/pypsa-eur/pull/3607) | #3607 | [file](../integrated-tool-2026-12-31/issues/04-shape-unit.md) |
| 05 | Shape: years, growth and judged years | 2 | review | - | [#3608](https://github.com/MLHaoChang/pypsa-eur/pull/3608) | #3608 | [file](../integrated-tool-2026-12-31/issues/05-shape-years-growth-and-judged-years.md) |
| 11 | Shape: branch | 2 | review | 09 | [#3613](https://github.com/MLHaoChang/pypsa-eur/pull/3613) | #3613 | [file](../integrated-tool-2026-12-31/issues/11-shape-branch.md) |
| 76 | Library: wrong and outdated values corrected | 2 | review | - | [#3604](https://github.com/MLHaoChang/pypsa-eur/pull/3604), [#3605](https://github.com/MLHaoChang/pypsa-eur/pull/3605) | #3604 and #3605; price outlooks and values by region follow | [file](../integrated-tool-2026-12-31/issues/76-library-wrong-and-outdated-values-corrected.md) |
| 83 | Planned stops and restarts of process units count | 2 | building | - | - | just started | [file](../integrated-tool-2026-12-31/issues/83-planned-stops-and-restarts-of-process-units-count.md) |
| 84 | A missed product costs its own price | 2 | building | - | - | same builder as 89, just started | [file](../integrated-tool-2026-12-31/issues/84-a-missed-product-costs-its-own-price.md) |
| 85 | The full year by default, for every template | 2 | building | - | [#3618](https://github.com/MLHaoChang/pypsa-eur/pull/3618) | first part: measure the full year and the three ways to plan the years | [file](../integrated-tool-2026-12-31/issues/85-the-full-year-by-default.md) |
| 87 | Needs made from arrivals, calls and counts | 2 | review | - | [#3622](https://github.com/MLHaoChang/pypsa-eur/pull/3622) | first of two parts: #3622 | [file](../integrated-tool-2026-12-31/issues/87-needs-from-arrivals-and-calls.md) |
| 89 | One default per parameter | 2 | building | - | - | just started | [file](../integrated-tool-2026-12-31/issues/89-one-default-per-parameter.md) |
| 92 | Sites in the United States | 2 | review | - | [#3620](https://github.com/MLHaoChang/pypsa-eur/pull/3620) | first of several parts: #3620 | [file](../integrated-tool-2026-12-31/issues/92-sites-in-the-united-states.md) |
| 25 | One calculation path for all templates | 3 | building | 04, 05, 10, 02, 03 | `claude/task-25-one-path-plan` | plan written; first: loops judge the worst stage, not the average | [file](../integrated-tool-2026-12-31/issues/25-one-calculation-path-for-all-templates.md) |
| 26 | Load flow for every stage | 3 | review | 25 | [#3601](https://github.com/MLHaoChang/pypsa-eur/pull/3601), [#3615](https://github.com/MLHaoChang/pypsa-eur/pull/3615) | #3601, then #3615 | [file](../integrated-tool-2026-12-31/issues/26-load-flow-for-every-stage.md) |
| 77 | Library: gaps closed, quality visible | 3 | building | 76 | - | US prices to 2050 checked; region of each value first | [file](../integrated-tool-2026-12-31/issues/77-library-gaps-closed-quality-visible.md) |
| 80 | Concentrator: several users on one site, each with a goal | 4 | building | 25 | - | code finished on the builder's machine, not pushed yet | [file](../integrated-tool-2026-12-31/issues/80-concentrator-several-users-on-one-site-each-with-a-goal.md) |
| - | Test the tool's assistant with a real model (ASSISTANT-TEST-1) | - | building | - | - | Approved by the owner. Budget and access are with the owner; ask before you spend anything. | no file yet |

## Waits for the owner (3)

| No. | Task | Step | Stage | Waits for | Change | Note | Issue |
|---|---|---|---|---|---|---|---|
| 13 | Shared parts: colours, type, rows, cards, tables, charts | 2 | planned | - | - | starts with your yes to the new pages | [file](../integrated-tool-2026-12-31/issues/13-shared-parts-colours-type-rows-cards-tables-charts.md) |
| 17 | Realistic models and example sites filled | 2 | planned | 06 | [#3600](https://github.com/MLHaoChang/pypsa-eur/pull/3600) | starts with your yes to the new pages | [file](../integrated-tool-2026-12-31/issues/17-realistic-models-and-example-sites-filled.md) |
| - | Page 'Calculation settings' directly before Calculate, in both modes (FINAL-SETTINGS-1) | - | planned | the owner's yes to the new pages; 14 | - | One place for the final parameters, among them the way to plan the years. Part of tasks 52 (Guided) and 63 (Expert). | no file yet |

## Waits for other tasks, in the order of the plan (73)

| No. | Task | Step | Stage | Waits for | Change | Note | Issue |
|---|---|---|---|---|---|---|---|
| 07 | Shape: connection | 2 | planned | 04 | - | - | [file](../integrated-tool-2026-12-31/issues/07-shape-connection.md) |
| 08 | Shape: time step | 2 | planned | 05 | - | - | [file](../integrated-tool-2026-12-31/issues/08-shape-time-step.md) |
| 09 | Shape: taken design and stored undo | 2 | planned | 04 | - | after 4 | [file](../integrated-tool-2026-12-31/issues/09-shape-taken-design-and-stored-undo.md) |
| 10 | Shape: need, product and goal | 2 | planned | 04 | - | - | [file](../integrated-tool-2026-12-31/issues/10-shape-need-product-and-goal.md) |
| 12 | Shape: one result record | 2 | planned | 05, 10 | - | - | [file](../integrated-tool-2026-12-31/issues/12-shape-one-result-record.md) |
| 14 | Page frame: step list, header, mode switch, undo, lock | 2 | planned | 13, 09 | - | - | [file](../integrated-tool-2026-12-31/issues/14-page-frame-step-list-header-mode-switch-undo-lock.md) |
| 15 | States as shared parts, small window and phone | 2 | planned | 13 | - | - | [file](../integrated-tool-2026-12-31/issues/15-states-as-shared-parts-small-window-and-phone.md) |
| 16 | Every engine input has a screen; texts in one place | 2 | planned | 13 | - | - | [file](../integrated-tool-2026-12-31/issues/16-every-engine-input-has-a-screen-texts-in-one-place.md) |
| 23 | Assistant: what page you are on, step and page list | 2 | planned | 04, 14 | - | - | [file](../integrated-tool-2026-12-31/issues/23-assistant-what-page-you-are-on-step-and-page-list.md) |
| 24 | Assistant: new panel with all 23 functions of today | 2 | planned | 23 | - | - | [file](../integrated-tool-2026-12-31/issues/24-assistant-new-panel-with-all-23-functions-of-today.md) |
| 18 | Diagram and Map as two views of one site | 3 | planned | 04, 07, 14, 17 | - | - | [file](../integrated-tool-2026-12-31/issues/18-diagram-and-map-as-two-views-of-one-site.md) |
| 19 | Site plan and 3D, move units, change the site area | 3 | planned | 18 | - | - | [file](../integrated-tool-2026-12-31/issues/19-site-plan-and-3d-move-units-change-the-site-area.md) |
| 20 | The unit's card with its values and time series | 3 | planned | 18, 09 | - | - | [file](../integrated-tool-2026-12-31/issues/20-the-unit-s-card-with-its-values-and-time-series.md) |
| 22 | Space of each unit shown and editable | 3 | planned | 19, 06 | - | - | [file](../integrated-tool-2026-12-31/issues/22-space-of-each-unit-shown-and-editable.md) |
| 27 | Remove the limits that stop large sites | 3 | planned | 25 | - | - | [file](../integrated-tool-2026-12-31/issues/27-remove-the-limits-that-stop-large-sites.md) |
| 28 | Study chain for every template | 3 | planned | 25, 29 | - | - | [file](../integrated-tool-2026-12-31/issues/28-study-chain-for-every-template.md) |
| 29 | Reliability base | 3 | planned | 03, 07, 08 | - | - | [file](../integrated-tool-2026-12-31/issues/29-reliability-base.md) |
| 37 | Scenarios that store only differences; compare more than two | 3 | planned | 11, 12 | - | - | [file](../integrated-tool-2026-12-31/issues/37-scenarios-that-store-only-differences-compare-more-than-two.md) |
| 42 | Start page | 3 | planned | 14 | - | - | [file](../integrated-tool-2026-12-31/issues/42-start-page.md) |
| 43 | Project pages: scenarios, versions, calculations, files, people | 3 | planned | 14, 37 | - | - | [file](../integrated-tool-2026-12-31/issues/43-project-pages-scenarios-versions-calculations-files-people.md) |
| 44 | Settings, help, sign-in and desktop app | 3 | planned | 14 | - | - | [file](../integrated-tool-2026-12-31/issues/44-settings-help-sign-in-and-desktop-app.md) |
| 78 | Library pages in the new design | 3 | planned | 14, 76 | - | - | [file](../integrated-tool-2026-12-31/issues/78-library-pages-in-the-new-design.md) |
| 86 | Cooling that stops in a transfer | 3 | planned | 02 | - | - | [file](../integrated-tool-2026-12-31/issues/86-cooling-that-stops-in-a-transfer.md) |
| 21 | Own 3D models, clear view, cables in the plan | 4 | planned | 19, 29 | - | - | [file](../integrated-tool-2026-12-31/issues/21-own-3d-models-clear-view-cables-in-the-plan.md) |
| 30 | Search: goal, prices and least cost for every site | 4 | planned | 29, 25 | - | - | [file](../integrated-tool-2026-12-31/issues/30-search-goal-prices-and-least-cost-for-every-site.md) |
| 31 | The assistant sets the goal, starts and stops the run | 4 | planned | 81, 23 | - | - | [file](../integrated-tool-2026-12-31/issues/31-the-assistant-sets-the-goal-starts-and-stops-the-run.md) |
| 32 | What a stricter goal costs, on request | 4 | planned | 81 | - | - | [file](../integrated-tool-2026-12-31/issues/32-what-a-stricter-goal-costs-on-request.md) |
| 33 | Growth and the hardest year of each stage | 4 | planned | 25, 30 | - | - | [file](../integrated-tool-2026-12-31/issues/33-growth-and-the-hardest-year-of-each-stage.md) |
| 34 | Existing equipment: retire, replace, convert, overhaul | 4 | planned | 25 | - | - | [file](../integrated-tool-2026-12-31/issues/34-existing-equipment-retire-replace-convert-overhaul.md) |
| 36 | Any energy type, needed or produced, with its own goal | 4 | planned | 25, 30 | - | - | [file](../integrated-tool-2026-12-31/issues/36-any-energy-type-needed-or-produced-with-its-own-goal.md) |
| 45 | Guided steps 1 to 3: place, years, site today | 4 | planned | 20, 25, 34 | - | - | [file](../integrated-tool-2026-12-31/issues/45-guided-steps-1-to-3-place-years-site-today.md) |
| 46 | Guided steps 4 and 5: needs, products, growth | 4 | planned | 45, 33, 36 | - | - | [file](../integrated-tool-2026-12-31/issues/46-guided-steps-4-and-5-needs-products-growth.md) |
| 47 | Guided step 6: one time series editor for both modes | 4 | planned | 14, 08 | - | - | [file](../integrated-tool-2026-12-31/issues/47-guided-step-6-one-time-series-editor-for-both-modes.md) |
| 50 | Guided steps 9 and 10: goal, outages, maintenance | 4 | planned | 14, 29 | - | - | [file](../integrated-tool-2026-12-31/issues/50-guided-steps-9-and-10-goal-outages-maintenance.md) |
| 60 | Expert: diagram, tree and properties | 4 | planned | 14, 20 | - | - | [file](../integrated-tool-2026-12-31/issues/60-expert-diagram-tree-and-properties.md) |
| 79 | The assistant in the library | 4 | planned | 24, 78 | - | - | [file](../integrated-tool-2026-12-31/issues/79-the-assistant-in-the-library.md) |
| 81 | Search: grid checks, strategy and one result for every site | 4 | planned | 30, 80 | - | - | [file](../integrated-tool-2026-12-31/issues/81-search-grid-checks-strategy-and-one-result-for-every-site.md) |
| 88 | Groups of loads, each with its own rule, switched off in order | 4 | planned | 10, 25, 29 | - | - | [file](../integrated-tool-2026-12-31/issues/88-groups-of-loads-with-an-order.md) |
| 90 | Electrolyser and synthesis as real machines | 4 | planned | 25, 76 | - | - | [file](../integrated-tool-2026-12-31/issues/90-electrolyser-and-synthesis-as-real-machines.md) |
| 35 | Existing equipment on offer in the search | 5 | planned | 34, 33 | - | - | [file](../integrated-tool-2026-12-31/issues/35-existing-equipment-on-offer-in-the-search.md) |
| 38 | Every year is solved for the investment case | 5 | planned | 03, 33, 34 | - | - | [file](../integrated-tool-2026-12-31/issues/38-every-year-is-solved-for-the-investment-case.md) |
| 39 | One money result, lifetime and investor view | 5 | planned | 38 | - | - | [file](../integrated-tool-2026-12-31/issues/39-one-money-result-lifetime-and-investor-view.md) |
| 40 | Site area as a soft limit in the optimisation | 5 | planned | 06, 25, 34 | - | - | [file](../integrated-tool-2026-12-31/issues/40-site-area-as-a-soft-limit-in-the-optimisation.md) |
| 41 | Site area in the search and in the verdict | 5 | planned | 40, 81 | - | - | [file](../integrated-tool-2026-12-31/issues/41-site-area-in-the-search-and-in-the-verdict.md) |
| 48 | Guided steps 7 and 8: what may be built, prices | 5 | planned | 46, 40, 22 | - | - | [file](../integrated-tool-2026-12-31/issues/48-guided-steps-7-and-8-what-may-be-built-prices.md) |
| 49 | Import from a grid code, a workbook or a diagram | 5 | planned | 45, 47 | - | - | [file](../integrated-tool-2026-12-31/issues/49-import-from-a-grid-code-a-workbook-or-a-diagram.md) |
| 51 | Guided steps 11 to 13: technical limits, CO2, money | 5 | planned | 50, 39 | - | - | [file](../integrated-tool-2026-12-31/issues/51-guided-steps-11-to-13-technical-limits-co2-money.md) |
| 52 | Guided step 14: check and calculate | 5 | planned | 50, 81 | - | - | [file](../integrated-tool-2026-12-31/issues/52-guided-step-14-check-and-calculate.md) |
| 53 | Result page: answer, site and need | 5 | planned | 20, 81, 12 | - | - | [file](../integrated-tool-2026-12-31/issues/53-result-page-answer-site-and-need.md) |
| 54 | All results: equipment and energy | 5 | planned | 53 | - | - | [file](../integrated-tool-2026-12-31/issues/54-all-results-equipment-and-energy.md) |
| 55 | All results: reliability and failures | 5 | planned | 53 | - | - | [file](../integrated-tool-2026-12-31/issues/55-all-results-reliability-and-failures.md) |
| 56 | All results: grid checks | 5 | planned | 53 | - | - | [file](../integrated-tool-2026-12-31/issues/56-all-results-grid-checks.md) |
| 57 | All results: money | 5 | planned | 53, 39 | - | - | [file](../integrated-tool-2026-12-31/issues/57-all-results-money.md) |
| 58 | Reports and the result workbook | 5 | planned | 53, 37 | - | - | [file](../integrated-tool-2026-12-31/issues/58-reports-and-the-result-workbook.md) |
| 59 | Files for the grid operator | 5 | planned | 56 | - | - | [file](../integrated-tool-2026-12-31/issues/59-files-for-the-grid-operator.md) |
| 61 | Expert: inputs | 5 | planned | 60, 47 | - | - | [file](../integrated-tool-2026-12-31/issues/61-expert-inputs.md) |
| 62 | Expert: goals, limits, CO2, money | 5 | planned | 60, 51 | - | - | [file](../integrated-tool-2026-12-31/issues/62-expert-goals-limits-co2-money.md) |
| 63 | Expert: studies and Calculate | 5 | planned | 60, 52 | - | - | [file](../integrated-tool-2026-12-31/issues/63-expert-studies-and-calculate.md) |
| 64 | Expert: results | 5 | planned | 60, 53 | - | - | [file](../integrated-tool-2026-12-31/issues/64-expert-results.md) |
| 91 | Wind and solar with battery, as a lender reads it | 5 | planned | 25 | - | - | [file](../integrated-tool-2026-12-31/issues/91-wind-and-solar-with-battery-as-a-lender-reads-it.md) |
| 65 | Expert: planning to dynamics | 6 | planned | 63 | - | - | [file](../integrated-tool-2026-12-31/issues/65-expert-planning-to-dynamics.md) |
| 66 | Explain this result, and how do I reach the goal? | 6 | planned | 24, 31, 53 | - | - | [file](../integrated-tool-2026-12-31/issues/66-explain-this-result-and-how-do-i-reach-the-goal.md) |
| 67 | Start from a brief | 6 | planned | 24, 49 | - | - | [file](../integrated-tool-2026-12-31/issues/67-start-from-a-brief.md) |
| 68 | A second look at the finished study | 6 | planned | 58, 66 | - | - | [file](../integrated-tool-2026-12-31/issues/68-a-second-look-at-the-finished-study.md) |
| 69 | New template: Port with shore power and e-methanol | 6 | planned | 27, 33, 34, 36 | - | - | [file](../integrated-tool-2026-12-31/issues/69-new-template-port-with-shore-power-and-e-methanol.md) |
| 70 | New template: Industrial plant | 6 | planned | 27, 33, 34, 36 | - | - | [file](../integrated-tool-2026-12-31/issues/70-new-template-industrial-plant.md) |
| 71 | New template: Truck charging | 6 | planned | 27, 33, 34, 36 | - | - | [file](../integrated-tool-2026-12-31/issues/71-new-template-truck-charging.md) |
| 72 | Proof: every template from start to report in both modes | 6 | planned | 48, 52, 58, 64, 39, 41 | - | - | [file](../integrated-tool-2026-12-31/issues/72-proof-every-template-from-start-to-report-in-both-modes.md) |
| 73 | Proof: blank project, imported model, workbook, diagram, desktop | 6 | planned | 72, 49 | - | - | [file](../integrated-tool-2026-12-31/issues/73-proof-blank-project-imported-model-workbook-diagram-desktop.md) |
| 74 | Proof: the whole job by chat only | 6 | planned | 72, 66 | - | - | [file](../integrated-tool-2026-12-31/issues/74-proof-the-whole-job-by-chat-only.md) |
| 75 | Comparison with outside tools and published cases | 6 | planned | 72 | - | - | [file](../integrated-tool-2026-12-31/issues/75-comparison-with-outside-tools-and-published-cases.md) |
| - | Every engine works with all three ways to plan the years (SOLVE-YEARS-2) | - | planned | 25; the figures of 85 | - | The three ways: all years together, stage by stage, stage by stage with a look ahead. Today the sizing loops and the coupling loop refuse stage by stage (`pypsa-gui/backend/services/adequacy/sizing_loop_runner.py`, `coupling_loop_runner.py`: search `myopic`), and no AC load flow runs after such a solve. Owner decisions SOLVE-YEARS-1 and -2. | no file yet |
| - | One check of all engines before a calculation (PRE-RUN-CHECK-1) | - | planned | 10; page part: 52 | - | Missing input stops the run and is named; an unusual value is a warning; otherwise 'ready'. Start from the check of the integrated design (#3583, live), which already names everything missing at once. | no file yet |

## Live (1)

| No. | Task | Step | Stage | Waits for | Change | Note | Issue |
|---|---|---|---|---|---|---|---|
| 01 | Plan, specs, function list and owner decisions on master | 1 | live | - | - | live 31 December | [file](../integrated-tool-2026-12-31/issues/01-plan-specs-function-list-and-owner-decisions-on-master.md) |
