# Task 25, first half: where one stage and several stages run different code (plan only)

Status: needs-triage (for the planning lead)
Read on master cf449f89, corrected on 31 December after the planning lead's reading; paths under `pypsa-gui/backend/`. Sources: `issues/25-*`, `../one-template-2026-12-30/spec.md`, a sweep of the code, and `tests/template_figures.py solve` for today's figures. No code was changed.

## 1. Three kinds of difference

**a. Two ways to ask "are there stages?"** `period_utils.has_stages(n)` (what is in service changes), `is_multi_period(n)` (the index has two levels), `len(n.investment_periods)`, `isinstance(n.snapshots, pd.MultiIndex)` and the setting `multi_investment_periods` are all in use, and they disagree for a network with one period. So "one stage" cannot become "a network with one period" before the guards read one predicate (the spec says the same).

**b. Studies that one side cannot run** (each is a refusal, not a different figure):

| Study | One stage | Several | Where today |
|---|---|---|---|
| Integrated design | runs | refused | integrated_design/engine.py:607-612, reliability.py:398 |
| Island study, fuel, island rows of grid readiness | runs | refused / "Not checked" | solver/island.py:175-188, 1170; adequacy/grid_readiness.py:2711-2718 |
| AC load flow, also after the optimisation | runs | refused | validation_service.py:409-417, 1321 (task 26 = issue 43) |
| Apply a point of the cost and reliability curve | runs | 422 | adequacy/front_runner.py:350 |
| Sizing loop | runs | refused | adequacy/sizing_loop_runner.py:503 |
| Contingency dispatch | runs | refused | solver/contingency_dispatch.py:197 |
| Linked representative days | runs | refused | solver/linked_periods.py:62, 128 |
| Rolling windows | runs | refused | validation_service.py:1069; solver_service.py:1364 |
| Period-by-period (myopic) solve | refused | runs | validation_service.py:1109-1143 |
| N-1 in one solve when branches change by stage | n/a | refused unless myopic | validation_service.py:770 |
| Investment case with a start date outside the active stages, or with bounds per vintage | n/a | refused | results/finance_case.py:3132-3174, 3310 |

**c. The same study, another rule or other data** (these move figures):

| What | One stage | Several | Where |
|---|---|---|---|
| Coupling and margin loops | judge the year | judge the average over the years | adequacy/coupling_loop_runner.py:512, 856; adequacy/margin_loop_runner.py:659, 1091. Its own issue 53 (STAGE-GOAL-1), not part of this task |
| Study verdict | one | the worst stage's | adequacy/eh_study.py:526-575 |
| Plan past its limits per period | not asked | thrown away as no result | solver_service.py:1766 |
| Headline cost | a year | a sum over the years | results/headline_kpis.py:549 |
| Data centre: losses of import and site transformer | modelled | set to 1.0, because the investment case refuses a grid connection with losses (`finance_case._lossy_poc`, 1096) | project_templates/eh_templates.py:1283-1286 |
| Data centre: new genset, CCGT, gas turbine, fuel cell on offer | one unit each | one unit per planning year (the one-stage units go at 1276, the per-year ones come from 1297); sizes, prices and failure data still to compare | eh_templates.py:1276-1312 |
| Data centre: investment-case rules and chapter | missing | there | run_profiles.py:795-853 |
| Data centre: IT load | can be changed | read-only, phases fixed | eh_templates.py:1526; frontend hubDesign/dcLoadForm.ts |
| Hydrogen hub: electrolyser lever | `p_nom` 150 MW | `p_nom_max` 80 MW on new units | run_profiles.py:915-928 |
| Microgrid: battery lever, assets the baseline keeps | `bess_new`, list in eh_templates.py:1855 | `bess_new_*`, a second list in eh_staged_hubs.py | run_profiles.py:1368; ic_counterfactual.py:258 |
| Builders and planning years | a function per template | `_staged_datacenter`, `eh_staged_hubs.py`, `eh_site.stage_network` | eh_templates.py:1015, 1061-1095, 1231-1327; eh_staged_hubs.py:93-311; eh_site.py:473 |

Keyed by template id today, to become data of the template: `flow_scope.py:213` and `NO_VERDICT_TEMPLATES` (547), `template_display_names.py:282`, `business_case/presets.py:47`, `run_profiles.MG_BESS`, `eh_templates._GRID_CONNECTION_LINKS` (262) and `NATIVE_PLANNING` (1015), `dc_backup.DC_TEMPLATES` (1647), `headline_kpis.MICROGRID_TEMPLATES`, `grid_readiness._LOAD_WORDS`, `ic_counterfactual.existing_assets`.

The other rows of table c were found by a search and read a few lines round the hit; each is read to the end of its function before its slice starts. Not read: `smoke/`, the frontend beyond the one form, period support inside the Monte Carlo and ranking engines (`eh_study._vintage_bounds_active` at 932 hints at more), and the report builders beyond `reports/chapters.py:1311`.

## 2. Which figures would move

Today's total cost of the solve, master cf449f89 (`tests/template_figures.py solve`; the wind and solar template stops there with `validation_failed`, so it has no figure here and needs its own look before slice 1):

| Template | Total cost | Basis |
|---|---|---|
| eh_datacenter | 48,127,671 | a year |
| eh_datacenter_staged | 630,881,504 | sum over the years |
| eh_h2_hub / _staged | 7,775,921 / 170,231,480 | a year / sum |
| eh_ammonia_staged | 176,431,536 | sum |
| eh_microgrid / _staged | 3,574,237 / 46,127,512 | a year / sum |
| eh_concentrator_staged | 235,073,117 | sum |

Moves only if the owner says yes; each row is its own question with a before and after table:

1. **Staged data centre with losses modelled** (1.0 → the one-stage values): import energy and its cost rise, the size of the connection may rise. The largest expected move. It needs a finance slice first: the investment case must bill a connection with losses, or the staged case is refused.
2. **Staged data centre, per-year candidates against the one-stage ones**: only if their sizes, prices or failure data differ; then the difference is the question.
3. **Hydrogen hub lever** (150 MW fixed against 80 MW ceiling on new units): only the sensitivity runs move, not the base solve.
4. **One-stage data centre gets the investment-case chapter**: new figures, none moves. The same refusal of a lossy connection may stop it, since the one-stage template keeps its losses.

The loops that judge the average are issue 53 and come before this task; their figures are reported there.

Must not move (the test of slices 1 to 4): every figure of every template as shipped, with its number of stages unchanged, and every stored project (OLD-PROJECTS-1: no repair code, so the old builders stay readable until no stored project needs them, or the generated network is the same to the last value).

## 3. Proposed slices (each one reviewer area, under about 1,500 lines)

| # | Slice | Figures | Reviewer |
|---|---|---|---|
| 1 | **Figures lock.** A test over all templates that holds cost, CO2, energy, sizes and the study verdict of today, within the solver's gap (HiGHS may stop at another plan within 0.01 %). Two parts: a quick test in CI on what goes into the solve (the built network's figures, no solve), and the full lock with solves, whose running time the PR states and which runs where the long tests run. Builds on the repair of the script for the wind and solar template that another session makes, and names the cause. | none | GK A2 |
| 2 | **One predicate for stages.** Two functions in `period_utils`: "how many stages" and "does what is in service change". The PR lists every caller it moves, the Monte Carlo and ranking engines, the reports and `smoke/` included. No guard is lifted yet. | none | GK A2 |
| 3 | **Template as data, part 1: the generator.** One builder reads a template's data (equipment, load, prices, goal, planning years) and gives the same network as today's builder, checked value by value for all nine and for the own site. The PR says where the app calls the builder for a project that exists already, so that no stored project is built anew. The differences of table c stay as marked entries in the data, not as code (`losses: 1.0`, `candidates: removed`). | none | GK A2 |
| 4 | **Template as data, part 2: registries.** The id-keyed lists above move into that data; `run_profiles` levers and the investment-case rules read it. A scanner test refuses a new comparison with a template id in engine code without a written reason. | none | GK app; Finance for the case rules |
| 5 | **Stage path, one stage as a stage count of 1.** The stager (`eh_site.stage_network`'s way) serves every template; "1 stage" gives the same network as today's one-stage builder. The PR names how the headline cost reads then (a year, as today for one stage). The acceptance test of TEMPLATE-MERGE-3 starts here with the long case: same chain with 1 and with several stages. | none for shipped templates | GK A2, SP18 |
| 6 | **The differences, one PR per owner question** (rows 1 to 4 of section 2), each with its table for Finance; the finance slice for a connection with losses comes first. | as the owner allows | GK A2, Finance |
| 7 | **Refusals of table b**, one study per PR, in the plan's order: island after B5 a's issue 02; sizing loop, contingency, linked days and curve point after that. Load flow per stage is task 26 and the integrated design is issue 39: neither is in this task. Where a study makes no sense, the refusal says why in plain words. | new figures only | per study |

Slices 1 and 2 can start at once and in parallel; 3 needs 1; 4 and 5 need 3; 6 needs 5 and the owner's answers; 7 follows the blocked-by list of the issue (04, 05, 10, 02, 03).

## 4. Questions for the planning lead to carry to the owner

1. Losses in the staged data centre: model them (figures rise) or keep 1.0 as a marked template value? Recommended: model them, with the table first.
2. Settled: the loops on the average are issue 53 and are built before this task.
3. Withdrawn: the staged data centre offers the four candidates, one per planning year.

## 5. Not done, and risks

- Nothing was solved twice: section 2 says which way a figure moves, not by how much.
- The sweep read the files named here; the Monte Carlo, ranking, report and `smoke/` code may hold more stage branches, which slice 2 has to list before it starts.
- The wind and solar template's figure is missing until the script's failure is understood.
