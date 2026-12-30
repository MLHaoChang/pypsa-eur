<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 03 — Results: best system per architecture, winning-system-type map, grid-extension break-even

Status: ready-for-agent; audit 2026-11-25: 03c done (#1435), 03d done (#1468); 03a service on master (`services/study/supply_architectures.py`, `test_homer_supply_architectures.py`; no own PR merge commit found); 03b-1 merged (#1617, runner, route, chat tools); left: 03b-2 the winner-map UI (no frontend consumer on master); partly done, checked 2026-12-30; left: The comparison and grid-extension figures exist, but there is no screen for the map of which system type wins.
Model: Sonnet for 03b and 03c; Opus for 03a
Reviewer: GK B; UX for 03b (and 03c if it adds a UI input)
Blocked by: 03b blocked by 03a; 03c independent
Size: 03a, 03b, 03c, three PRs
Type: task
Gated: yes (GK B, UX)
Spec: [spec.md](../spec.md) (HOMER-GAPS-1)

## What

Three result views HOMER Pro users expect:
- **Categorized results:** the best system for each architecture (for example PV + BESS, PV + genset, genset only, grid only), side by side.
- **Optimal system type map:** over two sensitivity variables (for example fuel price and solar resource), which architecture wins in each cell.
- **Grid-extension break-even distance:** the line length at which extending the grid costs the same as the off-grid system.

GridSpine has the sensitivity sweep (`run_sensitivity_sweep`), pairwise compare and tornado, but not these three views.

## Likely shape

Built on the existing sweep and compare: one sweep per architecture (assets switched off), a results table, a 2-D map chart, and a break-even figure from a grid-extension cost per km. Check ui-modern (charts) and the business-case break-even code for reuse.

## Triage

Confirm on master, split frontend and backend slices if needed, name the files and reviewers, and set the model tier.

## Comments

### Triage 2026-11-12

Master check (`23aa3bc8`): none of the three views exist; the building blocks do.
- Architecture comparison: not found. `services/dc_architecture.py:525` compares data-centre power chains only. Study options in `services/study/questions.py:79-90` (none, bess_1h/2h/4h, bess_pv_2h) have no genset-only or PV+genset option; the only "best" is the battery NPV in `services/study/findings.py:836`. Study options drop assets by omission (`questions.py:79-80`, "omitted, not zeroed"), which is the right way to switch an architecture off; `run_sensitivity_sweep` (`services/workflow_tools.py:603`) only sets attribute values.
- 2-D type map: not found. Sweep results render as a table (`frontend/src/components/SweepCard.tsx`); the only heatmaps are hour x day (`pages/results/HourDayHeatmap.tsx`); `chart_spec.py` has no frontend consumer.
- Grid-extension break-even: not found. `services/finance/business_case.py:731 break_even()` is a revenue-price break-even; `services/finance/breakeven.py:32` is island capability; cable per-km exists only as a capex basis (`campus_electrical_service.py:927`).
- Overlap: ui-modern 02 (energy chart kit) for the map chart; business-case break-even (G8) for the solver.

### Slices
- **03a** (backend) one study per architecture by omission, a categorized-results table of best per architecture (cost, capex, renewable fraction); a tool and route. Opus.
- **03b** (frontend + small backend) 2-D winner map over two sweep variables. Blocked by: 03a and ui-modern 02's chart kit landing, or a plain SVG grid if not.
- **03c** grid-extension break-even: typed EUR/km input, distance at which grid extension equals the off-grid NPV, reusing the `break_even()` bracketing. Independent.

### Acceptance
- [ ] 03a: results list one row per architecture with its best system; an architecture that is infeasible is listed as such, not dropped.
- [ ] 03a: assets are omitted, not zeroed (test).
- [ ] 03b: for a 3x3 grid, each cell shows the winning architecture; the legend names architectures; tooltip shows the cost gap to the runner-up.
- [x] 03c: break-even km equals the closed-form value on a linear-cost fixture; reports "no break-even" when grid is cheaper at any distance.
- [ ] Release-note fragment per PR.

### Likely files
`services/study/questions.py`, `services/study/findings.py`, `routers/studies.py`, `services/finance/business_case.py`, `frontend/src/pages/decision/*`, `components/SweepCard.tsx`.

### Tests
`backend/tests/test_study_tornado_routes.py` pattern; new `test_homer_architectures.py`, `test_homer_grid_extension_breakeven.py`; vitest beside `SweepCard.test.tsx`.

### 03a plan GO, GK B (50), 2026-11-12

The source is the base project's saved network. Named "supply architecture" (G11). Conditions and where each is held:
- G1 pins the source: the record keeps the base fingerprint and row id, and GET reads `stale` (`test_an_edited_base_reads_stale`).
- G2: slacks are never members and never a supply (`test_a_slack_is_never_a_member_nor_a_supply`).
- G3: omit removes members and their dependants, and an unsupplied load bus is not listed (`test_omit_*`, `test_a_load_bus_with_no_supply_path_is_not_listed`).
- G4: cost uses the runner's reading; capex is None when any extendable member lacks overnight cost (`test_row_reads_cost_capex_and_sizes`, `test_capex_is_unavailable_*`).
- G5: renewable fraction is weighted, uses served load less shortfall, counts import gross, and has a 0/0 guard (`test_renewable_fraction_*`).
- G6 statuses: ok / infeasible / failed / not_reached, in rank order (`test_compare_lists_every_status_and_ranks_them`, route tests).
- G7: forks are deleted on every path (`test_a_solver_exception_*`, `test_a_worker_exception_leaves_no_fork`, abort test).
- G8: one study slot. A run, a tornado or a second comparison is refused while one runs, and so is a delete. Budget and `budget_solves` work as for the tornado (`test_abort_marks_the_rest_not_reached_and_one_slot_at_a_time`, `test_budget_caps_the_run`).
- G9: `schema_version`; an unknown one reads `not_evaluated` (`test_unknown_schema_version_reads_not_evaluated`), and never-run returns 404.
- G10: `compare_supply_architectures` (execution_long_running, INPROC_SOLVER job) and `get_supply_architectures` (read) (`test_chat_tools_*`).
- G11: the name is "supply architecture" in code, the tools and `pypsa-gui/CONTEXT.md`.
- G12: mutants are listed in the PR body.

### 03c plan GO, GK B, 2026-11-12
- C1: closed form `km* = (offgrid_npc - grid_supply_npc - fixed_eur) / eur_per_km`; no solver, `business_case.py` untouched (`test_c1_closed_form_by_hand`).
- C2: `offgrid_cheaper_everywhere` (grid cost at 0 km above off-grid), `grid_cheaper_everywhere` (0 EUR/km, grid cheaper at 0 km), `beyond_max_km` (km reported), and grid cost == off-grid is `break_even` at 0 km (`test_c2_*`).
- C3: `grid_supply_npc` is required, no default (`test_c3_grid_supply_npc_is_required`).
- C4: off-grid basis (currency, currency year, discount rate, horizon) is echoed; a different currency or year, or a missing basis, refuses (`test_c4_*`).
- C5: every float finite, `eur_per_km >= 0`, `max_km > 0` (`test_c5_bad_numbers_are_not_established_never_zero`).
- C6: service plus tests only. The tool and route are a follow-up slice, after the harness PRs land; `offgrid_npc` and its basis are then read from the stored 03a result by id, never typed by the model. Filed as [03d-grid-extension-break-even-tool.md](03d-grid-extension-break-even-tool.md).

### 03b-1 plan GO, GK B (62), 2026-11-17

Split by the coordinator (PR-SIZE-1): 03b-1 = runner, route, chat tools and confirmation data; 03b-2 = the map UI and reader (GK B + UX). Conditions and where each is held:
- V1: each axis value is finite, above 0 and at most 10, 2 to 5 values, refused 422 otherwise (`test_bad_axes_are_refused_with_a_kind`, `test_an_axis_value_that_is_not_a_finite_multiplier_up_to_ten_is_refused`).
- V2: a solar or wind multiplier is clipped at nameplate; each cell records the clipped share of the resource energy (`test_a_resource_multiplier_is_clipped_*`, `test_a_cell_names_its_clipped_resource`).
- V3: a capital cost counts only on extendable assets; Load scales its static and time-series values; the fuel price leaves slacks out; membership is 03a's `classify` (`test_a_capital_cost_counts_*`, `test_load_scales_*`, `test_the_fuel_price_never_touches_a_shortfall_slack`).
- V4: a multiplier makes a negative price more negative and keeps zero (`test_a_multiplier_makes_a_negative_price_*`).
- V5: solves charged equal solves run; 120 allowed, 121 refused naming the count (`test_the_solve_budget_boundary_*`, `test_the_solves_charged_are_the_solves_run`).
- V6: the cells run inside `PyPSAService.solving_context`; the saved project is unchanged after a run; forks are deleted on success, abort and exception (`test_a_run_leaves_the_saved_project_as_it_was`, `test_abort_*`, `test_a_worker_exception_*`).
- V7: `all_solved` per cell, gap null under two ok rows; an unreadable or unknown record reads not_evaluated.
- V8: route registry, disposition, ACL, write-surface and golden-coverage tests, assistant inventory, route parity and control matrix pass; the new kinds are in `tool-error-kinds.d/claude-homer-03b-system-type-map.json`.
- V9 (option 1): `harness/system_map_card.py` carries the confirmation data. Its digest binds the shown arguments (variable ids, every axis value, the tool arguments) plus the saved base's revision and nothing else; the derived architectures and solve count must equal what the card computed at approval. The architecture labels and the solve count enter the digest in 03b-2, with their rendering.
- V10: until 03b-2 the result surfaces only in the chat read; it shares the one study slot with 03a and the tornado.

## Audit (2026-11-25)

- 2026-11-25 audit: checked merge log for #1435, #1468, #1617; supply_architectures.py:28,77 lists infeasible rows; test_homer_supply_architectures.py:157 omit-not-zero; grep of frontend/src finds no system-type-map component. The 03a PR number was not found in master's history, so the 03a and 03b acceptance boxes were left unticked.
