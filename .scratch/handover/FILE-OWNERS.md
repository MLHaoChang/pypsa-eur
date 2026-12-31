# Who may change which file

The tables are written by `tools/register.py` on 31 December 2026, 10:24 UTC. 3436 files are touched by more than one open pull request, 1069 of them code. All of them: `data/file-owners.tsv`.

## The rule

One file, one active owner. The owner is the pull request that lands next. Everybody else writes new files, waits, or joins master once after the owner has landed. A new task that needs one of the files below starts only when the list for that file is empty or its turn has come.

## Hot files

| File or folder | What it decides | Owner now | Then | New work there |
|---|---|---|---|---|
| `pypsa-gui/backend/services/adequacy/` (reliability) | hours without supply, goals, loops | the successor of #3295 (builder of the failure data) | #3314 #3328 #3331, #3473, #3497, #3276, #3304, then #3324, #3317 #3390 #3437, #3343 #3391, #3508, #3170, #3279; #3385 #3404 come back later | none before #3497 is live; task 29 follows |
| `coupling_loop_runner.py`, `margin_loop_runner.py`, `mc_loop_runner.py`, `sizing_loop_runner.py` (same folder) | the searches | #3295's successor, then #3317 | `claude/loops-judge-every-stage` (task 25), then tasks 95, 97 | no second change to the way a loop reads stages |
| `validation_service.py` | the 49 input checks | the landing order of `PRS.md` | tasks 95 and 101 part 2 | write checks in a new file (task 101 part 1) |
| `flow_service.py`, `flow_sections.py` | the one list of what is missing | same | task 101 part 2, then 102 | no second list of checks anywhere |
| `project_templates/eh_templates.py`, `eh_staged_hubs.py` | the example sites | #3295's successor (failure data), #3231 | task 84, task 25 slice 3 (one generator), task 85 | values come from the library (76), never typed again |
| `services/integrated_design/` | goal, search, one result | #3600, #3602 | #3547, then tasks 30, 81, 99 | extend `run.py`; no second search |
| `services/results/finance_case.py`, `services/finance/` | the investment case | #3315 with #3327 | #3560's new version, #3628, #3620, #3231, then tasks 38, 39, 84 | nothing before #3560 is back, except #3620 and #3628 |
| `services/solver_service.py`, `services/solver/` | the optimisation | #3315 with #3327 | #3447, #3416, #3601 with #3615 and #3632, issue 49, then task 25 | new modules only |
| `services/campus_electrical_service.py`, `gridspine/drivers/campus_study.py`, `gridspine/static/campus_*.py` | the grid study | #3383 | #3606, #3224, #3256, #3272, #3336, #3594, then fault 5 of task 02, #3617 and the other switch parts | #3224 and #3606 change the same lines: whoever lands second joins |
| `services/chat_tools.py`, `harness/catalogue.py`, `harness/catalogue_tools/` | the assistant's tools | the next one in `PRS.md` | tasks 23, 24, 111 | one new file per tool group under `catalogue_tools/`; the list of abilities is written by its script, never by hand |
| `services/solve_queue.py` | what runs when | the next one in `PRS.md` | task 106 part 2 | `services/run_slots.py` (task 106 part 1) is a new file |
| `services/adequacy/engine_revision.py` | makes old results read "out of date" | 17 #3301, 18 #3497, 19 #3276, 20 #3304 | next free number: 21 | the merge lead gives the number at landing |
| `models/schemas.py`, `frontend/src/api/types.ts` | shapes of requests and answers | the next one in `PRS.md` | - | add fields at the end of their group |
| `scripts/coord/`, `.github/workflows/`, test shards, lock files | what may land | #3603 with #3609, #3611 in batch 87 | #3614 (owner has said yes) | the owner approves each exact version |

## Versions that must not be used

- `072d2cda` of #3560 is withdrawn. #3401, #3447, #3547, #3430 and #3269 still hold it: they wait for the new version or take the old one out.
- #3295 at `290baf48` holds a batch that was closed. Its content comes back in a new pull request.
- Heads of the closed #3616 and #3621, and of closed batches (`MASTER-STATUS.md`), never land.

## Code files that 8 or more open pull requests touch

**Owner** is the next one to land; the others take master in after it. A pull request built on another one lists that one's files too, so the counts are upper limits.

| File | PRs | Owner now | Landing order |
|---|---|---|---|
| `pypsa-gui/backend/services/adequacy/grid_readiness.py` | 37 | #3600 | #3600 #3383 #3606 #3604 #3602 #3224 #3256 #3272 #3336 #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3560 #3401 #3447 #3547 #3430 #3269 #3617 #3594 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3186 #3273 #3335 #3392 |
| `pypsa-gui/backend/services/campus_electrical_service.py` | 35 | #3600 | #3600 #3383 #3606 #3604 #3602 #3224 #3256 #3272 #3336 #3314 #3328 #3331 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3408 #3296 #3617 #3615 #3632 #3594 #3439 #3448 #3455 #3238 #3243 #3385 #3404 #3231 #3392 #3635 |
| `pypsa-gui/backend/services/run_gates.py` | 35 | #3301 | #3301 #3600 #3383 #3602 #3314 #3328 #3331 #3497 #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3170 #3560 #3401 #3447 #3547 #3430 #3269 #3416 #3408 #3594 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 #3656 |
| `pypsa-gui/backend/routers/results.py` | 34 | #3600 | #3600 #3602 #3272 #3336 #3497 #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3170 #3560 #3401 #3447 #3547 #3430 #3269 #3416 #3615 #3632 #3594 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3625 |
| `pypsa-gui/backend/services/adequacy/eh_study.py` | 34 | #3301 | #3301 #3600 #3602 #3314 #3328 #3331 #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3170 #3560 #3401 #3447 #3547 #3269 #3416 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3392 #3656 |
| `pypsa-gui/backend/services/adequacy/mc_loop_runner.py` | 34 | #3301 | #3301 #3600 #3602 #3314 #3328 #3331 #3473 #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3560 #3401 #3447 #3547 #3269 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3392 #3625 #3656 |
| `pypsa-gui/backend/services/adequacy/mc.py` | 33 | #3301 | #3301 #3600 #3602 #3314 #3328 #3331 #3473 #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3279 #3560 #3401 #3447 #3547 #3269 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3335 #3392 #3656 |
| `pypsa-gui/backend/services/adequacy/eh_stages.py` | 31 | #3301 | #3301 #3600 #3602 #3314 #3328 #3331 #3473 #3497 #3276 #3304 #3390 #3437 #3343 #3391 #3508 #3279 #3560 #3401 #3447 #3547 #3269 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 #3647 |
| `pypsa-gui/backend/services/adequacy/link_supply.py` | 31 | #3301 | #3301 #3600 #3602 #3314 #3328 #3331 #3473 #3497 #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3279 #3560 #3401 #3447 #3547 #3269 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3335 #3392 |
| `pypsa-gui/backend/services/adequacy/coupling_loop_runner.py` | 30 | #3301 | #3301 #3314 #3328 #3331 #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3170 #3560 #3401 #3447 #3269 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3392 #3656 |
| `pypsa-gui/backend/services/adequacy/margin_loop_runner.py` | 30 | #3301 | #3301 #3314 #3328 #3331 #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3170 #3560 #3401 #3447 #3269 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3392 #3656 |
| `pypsa-gui/backend/services/integrated_design/inputs.py` | 30 | #3600 | #3600 #3602 #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3560 #3401 #3447 #3547 #3430 #3269 #3408 #3594 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3186 #3335 #3392 #3656 |
| `pypsa-gui/frontend/src/api/campusElectrical.ts` | 30 | #3600 | #3600 #3383 #3606 #3604 #3602 #3224 #3256 #3272 #3336 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3296 #3617 #3594 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3186 #3335 #3392 #3653 |
| `pypsa-gui/frontend/src/pages/hubDesign/cards/ResultsCard.tsx` | 30 | #3600 | #3600 #3602 #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3560 #3401 #3447 #3547 #3430 #3269 #3594 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3392 #3656 |
| `pypsa-gui/backend/services/adequacy/eh_review.py` | 29 | #3301 | #3301 #3314 #3328 #3331 #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3560 #3401 #3447 #3269 #3416 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3186 #3335 #3392 #3656 |
| `pypsa-gui/backend/services/solver/solve_rules.py` | 29 | #3315 | #3315 #3327 #3301 #3383 #3602 #3314 #3328 #3331 #3276 #3560 #3401 #3447 #3547 #3269 #3416 #3408 #3601 #3615 #3632 #3594 #3439 #3455 #3238 #3243 #3231 #3335 #3392 #3647 #3635 |
| `pypsa-gui/backend/services/validation_service.py` | 29 | #3301 | #3301 #3383 #3602 #3314 #3328 #3331 #3473 #3276 #3317 #3390 #3437 #3560 #3401 #3447 #3547 #3269 #3601 #3615 #3632 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 #3656 |
| `pypsa-gui/backend/services/adequacy/engine_revision.py` | 28 | #3301 | #3301 #3600 #3383 #3602 #3314 #3328 #3331 #3497 #3276 #3304 #3317 #3390 #3437 #3343 #3391 #3508 #3560 #3547 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 #3647 |
| `pypsa-gui/backend/services/campus_island_report.py` | 28 | #3600 | #3600 #3383 #3606 #3604 #3602 #3224 #3256 #3272 #3336 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3408 #3296 #3617 #3594 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `pypsa-gui/backend/services/solver_service.py` | 28 | #3600 | #3600 #3383 #3602 #3314 #3328 #3331 #3276 #3170 #3560 #3401 #3447 #3547 #3430 #3269 #3416 #3601 #3615 #3632 #3594 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 |
| `pypsa-gui/backend/harness/catalogue_tools/campus_electrical.py` | 27 | #3600 | #3600 #3383 #3606 #3604 #3602 #3224 #3256 #3272 #3336 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3296 #3617 #3594 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `pypsa-gui/backend/models/schemas.py` | 27 | #3600 | #3600 #3602 #3276 #3317 #3390 #3437 #3560 #3401 #3447 #3547 #3430 #3269 #3416 #3594 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3186 #3335 #3392 #3629 #3656 #3650 |
| `pypsa-gui/backend/services/adequacy/mc_zonal.py` | 27 | #3301 | #3301 #3600 #3602 #3314 #3328 #3331 #3473 #3497 #3304 #3324 #3390 #3437 #3343 #3391 #3508 #3279 #3560 #3401 #3447 #3547 #3269 #3439 #3455 #3238 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/issue_titles.py` | 27 | #3301 | #3301 #3383 #3602 #3314 #3328 #3331 #3276 #3317 #3390 #3437 #3560 #3401 #3447 #3547 #3269 #3601 #3615 #3632 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 |
| `pypsa-gui/frontend/src/api/simulation.ts` | 27 | #3315 | #3315 #3327 #3473 #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3170 #3416 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3392 #3656 #3647 |
| `pypsa-gui/frontend/src/pages/results/LoopPanel.tsx` | 27 | #3301 | #3301 #3314 #3328 #3331 #3497 #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3170 #3560 #3401 #3447 #3269 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3335 #3392 |
| `pypsa-gui/frontend/src/pages/results/MarginLoopPanel.tsx` | 27 | #3301 | #3301 #3314 #3328 #3331 #3497 #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3170 #3560 #3401 #3447 #3269 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3335 #3392 |
| `pypsa-gui/backend/services/adequacy/critical_feeders.py` | 26 | #3301 | #3301 #3314 #3328 #3331 #3497 #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3560 #3401 #3447 #3269 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3335 #3392 |
| `pypsa-gui/backend/services/adequacy/range_certificate.py` | 26 | #3301 | #3301 #3314 #3328 #3331 #3497 #3276 #3324 #3317 #3390 #3437 #3508 #3560 #3401 #3447 #3269 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3186 #3335 #3392 #3656 |
| `pypsa-gui/backend/services/flow_service.py` | 26 | #3600 | #3600 #3602 #3276 #3317 #3390 #3437 #3343 #3391 #3560 #3401 #3447 #3547 #3430 #3269 #3594 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3335 #3392 #3656 |
| `pypsa-gui/backend/services/results/finance_case.py` | 26 | #3315 | #3315 #3327 #3383 #3272 #3336 #3314 #3328 #3331 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3416 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 #3628 #3647 |
| `pypsa-gui/frontend/src/pages/results/adequacy.tsx` | 26 | #3301 | #3301 #3314 #3328 #3331 #3473 #3497 #3276 #3304 #3317 #3390 #3437 #3508 #3560 #3401 #3447 #3269 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3335 #3392 |
| `gridspine/drivers/campus_study.py` | 25 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3314 #3328 #3331 #3276 #3560 #3269 #3296 #3617 #3594 #3439 #3448 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `pypsa-gui/backend/services/adequacy/lole_verdict.py` | 25 | #3301 | #3301 #3314 #3328 #3331 #3497 #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3560 #3401 #3447 #3269 #3439 #3238 #3243 #3385 #3404 #3231 #3186 #3335 #3392 |
| `pypsa-gui/backend/services/adequacy/range_text.py` | 25 | #3301 | #3301 #3314 #3328 #3331 #3497 #3276 #3324 #3317 #3390 #3437 #3508 #3560 #3401 #3447 #3269 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 #3656 |
| `pypsa-gui/backend/services/flow_sections.py` | 25 | #3301 | #3301 #3383 #3602 #3314 #3328 #3331 #3276 #3317 #3390 #3437 #3560 #3401 #3447 #3547 #3269 #3601 #3615 #3632 #3439 #3455 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/frontend/src/api/types.ts` | 25 | #3301 | #3301 #3600 #3602 #3276 #3317 #3390 #3437 #3560 #3401 #3447 #3547 #3430 #3269 #3416 #3594 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3186 #3335 #3392 |
| `pypsa-gui/backend/services/reports/evidence.py` | 24 | #3600 | #3600 #3602 #3497 #3276 #3324 #3343 #3391 #3508 #3560 #3401 #3447 #3547 #3430 #3269 #3594 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3335 #3392 |
| `pypsa-gui/frontend/src/pages/results/investment/financeModel.ts` | 24 | #3315 | #3315 #3327 #3605 #3272 #3336 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3416 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 #3628 #3647 |
| `pypsa-gui/backend/harness/edit_card_campus.py` | 23 | #3600 | #3600 #3606 #3604 #3602 #3224 #3256 #3272 #3336 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3617 #3594 #3439 #3455 #3238 #3243 #3385 #3404 |
| `pypsa-gui/backend/routers/compare.py` | 23 | #3600 | #3600 #3602 #3276 #3317 #3390 #3437 #3560 #3401 #3447 #3547 #3430 #3269 #3594 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3186 #3335 #3392 |
| `pypsa-gui/backend/services/adequacy/copt.py` | 23 | #3301 | #3301 #3600 #3602 #3473 #3276 #3304 #3317 #3390 #3437 #3343 #3391 #3279 #3547 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 #3656 |
| `pypsa-gui/backend/services/chat_tools.py` | 23 | #3272 | #3272 #3336 #3276 #3317 #3390 #3437 #3560 #3401 #3447 #3547 #3430 #3269 #3416 #3632 #3439 #3238 #3243 #3231 #3335 #3392 #3629 #3642 #3640 |
| `pypsa-gui/frontend/src/pages/results/EhReferenceDesignPanel.tsx` | 23 | #3497 | #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3401 #3416 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3392 #3656 |
| `pypsa-gui/backend/project_templates/eh_staged_hubs.py` | 22 | #3600 | #3600 #3602 #3276 #3317 #3390 #3437 #3560 #3401 #3447 #3547 #3430 #3269 #3594 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3656 |
| `pypsa-gui/frontend/src/pages/results/McPanel.tsx` | 22 | #3497 | #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3401 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3392 #3656 |
| `gridspine/producers/campus.py` | 21 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3314 #3328 #3331 #3276 #3560 #3617 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `pypsa-gui/backend/services/solver/island.py` | 21 | #3600 | #3600 #3602 #3276 #3170 #3560 #3401 #3447 #3547 #3430 #3269 #3408 #3594 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3637 #3635 |
| `pypsa-gui/backend/services/adequacy/demand.py` | 20 | #3301 | #3301 #3314 #3328 #3331 #3276 #3317 #3390 #3437 #3343 #3391 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 #3647 |
| `pypsa-gui/backend/services/adequacy/front.py` | 20 | #3497 | #3497 #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3401 #3416 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3335 #3392 |
| `pypsa-gui/backend/services/adequacy/rare_outages.py` | 20 | #3473 | #3473 #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 #3656 |
| `pypsa-gui/backend/services/adequacy/rbd.py` | 20 | #3383 | #3383 #3314 #3328 #3331 #3473 #3276 #3317 #3390 #3437 #3343 #3391 #3279 #3560 #3439 #3455 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/adequacy/run_assumptions.py` | 20 | #3473 | #3473 #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 #3656 |
| `pypsa-gui/backend/services/campus_island_cuts.py` | 20 | #3600 | #3600 #3602 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3296 #3594 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 #3635 |
| `pypsa-gui/backend/services/solver/diagnostics.py` | 20 | #3600 | #3600 #3383 #3602 #3314 #3328 #3331 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3594 #3439 #3455 #3238 #3243 #3231 #3635 |
| `pypsa-gui/frontend/src/pages/CampusElectricalPanel.tsx` | 20 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3390 #3437 #3269 #3617 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `pypsa-gui/frontend/src/pages/CompareView.tsx` | 20 | #3600 | #3600 #3602 #3276 #3317 #3390 #3437 #3560 #3401 #3447 #3547 #3430 #3269 #3594 #3439 #3238 #3243 #3231 #3186 #3335 #3392 |
| `pypsa-gui/frontend/src/pages/hubDesign/headline.ts` | 20 | #3497 | #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3401 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3186 #3335 #3392 |
| `pypsa-gui/backend/harness/docs/durable-tasks.md` | 19 | #3600 | #3600 #3602 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3408 #3594 #3439 #3455 #3238 #3243 #3385 #3404 #3335 #3635 |
| `pypsa-gui/backend/harness/outcomes.py` | 19 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3314 #3328 #3331 #3276 #3560 #3617 #3455 #3243 #3231 #3335 #3392 #3650 |
| `pypsa-gui/backend/routers/campus_electrical.py` | 19 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3401 #3617 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3186 #3335 #3392 |
| `pypsa-gui/backend/services/adequacy/copt_endpoint.py` | 19 | #3473 | #3473 #3276 #3304 #3324 #3317 #3390 #3437 #3343 #3391 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3335 #3392 |
| `pypsa-gui/backend/services/adequacy/sizing_loop_runner.py` | 19 | #3276 | #3276 #3317 #3390 #3437 #3343 #3391 #3170 #3560 #3401 #3416 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/adequacy/study_report.py` | 19 | #3301 | #3301 #3600 #3602 #3314 #3328 #3331 #3473 #3497 #3343 #3391 #3508 #3547 #3439 #3455 #3238 #3385 #3404 #3231 #3157 |
| `pypsa-gui/backend/services/run_actions.py` | 19 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3408 #3617 #3594 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 #3635 |
| `pypsa-gui/frontend/src/pages/CampusIslandCutsSection.tsx` | 19 | #3600 | #3600 #3602 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3296 #3594 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `pypsa-gui/frontend/src/pages/CampusIslandSection.tsx` | 19 | #3600 | #3600 #3602 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3594 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 #3635 |
| `pypsa-gui/frontend/src/pages/hubDesign/cards/ResultsHeadline.tsx` | 19 | #3497 | #3497 #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3401 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3186 #3335 #3392 |
| `gridspine/ingest/campus.py` | 18 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3269 #3617 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `pypsa-gui/backend/harness/edit_card.py` | 18 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3497 #3276 #3343 #3391 #3508 #3617 #3243 #3385 #3404 #3231 #3392 #3648 |
| `pypsa-gui/backend/services/_project_write_rules.py` | 18 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3390 #3437 #3617 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `pypsa-gui/backend/services/adequacy/eh_report.py` | 18 | #3276 | #3276 #3317 #3390 #3437 #3343 #3391 #3416 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3392 |
| `pypsa-gui/backend/services/adequacy/eh_study_runner.py` | 18 | #3497 | #3497 #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3401 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/campus_island_verdict.py` | 18 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3296 #3617 #3594 #3439 #3455 #3238 #3243 #3385 #3404 #3635 |
| `pypsa-gui/backend/services/grid_compliance/sources.py` | 18 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3314 #3328 #3331 #3276 #3560 #3617 #3439 #3238 #3243 #3231 #3392 |
| `pypsa-gui/backend/services/reports/network_chapters.py` | 18 | #3315 | #3315 #3327 #3600 #3602 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3615 #3632 #3594 #3243 #3231 #3335 #3647 |
| `pypsa-gui/backend/services/results_workbook/views_network.py` | 18 | #3315 | #3315 #3327 #3383 #3314 #3328 #3331 #3276 #3560 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 #3647 |
| `pypsa-gui/frontend/scripts/template-journeys.mjs` | 18 | #3497 | #3497 #3276 #3317 #3390 #3437 #3508 #3401 #3416 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 #3656 |
| `pypsa-gui/frontend/src/pages/CampusFileForm.tsx` | 18 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3269 #3617 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `pypsa-gui/frontend/src/pages/hubDesign/chapters.ts` | 18 | #3276 | #3276 #3324 #3317 #3390 #3437 #3401 #3296 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3186 #3335 #3392 #3628 |
| `gridspine/static/campus_sc.py` | 17 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3617 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `gridspine/static/frequency.py` | 17 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3296 #3617 #3594 #3439 #3455 #3238 #3243 #3385 #3404 |
| `gridspine/static/island_hours.py` | 17 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3617 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `gridspine/static/island_sc.py` | 17 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3617 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `pypsa-gui/backend/harness/catalogue.py` | 17 | #3276 | #3276 #3317 #3390 #3437 #3560 #3401 #3447 #3547 #3430 #3269 #3439 #3238 #3243 #3231 #3335 #3392 #3629 |
| `pypsa-gui/backend/harness/catalogue_tools/adequacy_studies.py` | 17 | #3497 | #3497 #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3170 #3401 #3238 #3243 #3385 #3404 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/adequacy/coupling.py` | 17 | #3497 | #3497 #3317 #3390 #3437 #3343 #3391 #3508 #3170 #3439 #3455 #3238 #3385 #3404 #3231 #3186 #3335 #3656 |
| `pypsa-gui/backend/services/adequacy/dc_backup.py` | 17 | #3276 | #3276 #3317 #3390 #3437 #3343 #3391 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3186 #3335 #3392 #3653 |
| `pypsa-gui/backend/services/adequacy/elcc.py` | 17 | #3497 | #3497 #3304 #3317 #3390 #3437 #3343 #3391 #3508 #3279 #3439 #3455 #3238 #3385 #3404 #3231 #3335 #3656 |
| `pypsa-gui/backend/services/adequacy/site_peak.py` | 17 | #3383 | #3383 #3314 #3328 #3331 #3276 #3317 #3390 #3437 #3343 #3391 #3560 #3455 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/finance/export_xlsx.py` | 17 | #3600 | #3600 #3602 #3272 #3336 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3594 #3455 #3238 #3243 #3385 #3404 |
| `pypsa-gui/backend/services/library/defaults_pack/README.md` | 17 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3617 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 #3627 |
| `pypsa-gui/backend/services/results_workbook/views_grid.py` | 17 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3269 #3296 #3617 #3439 #3455 #3238 #3243 #3231 #3392 |
| `pypsa-gui/backend/services/workflow_tools.py` | 17 | #3600 | #3600 #3602 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3594 #3439 #3455 #3238 #3243 #3385 #3404 #3231 |
| `pypsa-gui/frontend/src/api/flow.ts` | 17 | #3600 | #3600 #3602 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3594 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `pypsa-gui/frontend/src/components/activityWords.ts` | 17 | #3497 | #3497 #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3170 #3401 #3238 #3243 #3385 #3404 #3231 #3335 #3392 |
| `pypsa-gui/frontend/src/pages/results/investment/InvestmentCaseView.tsx` | 17 | #3605 | #3605 #3272 #3336 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3455 #3238 #3243 #3385 #3404 #3231 #3628 |
| `pypsa-gui/frontend/src/test/fixtures/templateParity.generated.json` | 17 | #3276 | #3276 #3317 #3390 #3437 #3560 #3401 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3335 #3392 #3656 |
| `gridspine/drivers/year_study.py` | 16 | #3383 | #3306 #3383 #3314 #3328 #3331 #3276 #3560 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3647 #3646 |
| `gridspine/handoff/test_battery.py` | 16 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3617 #3439 #3448 #3455 #3238 #3243 #3385 #3404 |
| `gridspine/schema/island.py` | 16 | #3600 | #3600 #3602 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3594 #3439 #3455 #3238 #3243 #3385 #3404 |
| `gridspine/static/campus_compliance.py` | 16 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3269 #3617 #3455 #3238 #3243 #3231 #3273 #3392 |
| `gridspine/static/campus_reactive.py` | 16 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3269 #3617 #3455 #3238 #3243 #3231 #3273 #3392 |
| `pypsa-gui/backend/project_templates/eh_concentrator_staged/eh_template.json` | 16 | #3276 | #3276 #3317 #3390 #3437 #3401 #3416 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3335 #3656 |
| `pypsa-gui/backend/project_templates/eh_templates.py` | 16 | #3276 | #3276 #3317 #3390 #3437 #3401 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3656 |
| `pypsa-gui/backend/routers/network.py` | 16 | #3276 | #3276 #3317 #3390 #3437 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 #3629 #3656 #3650 |
| `pypsa-gui/backend/routers/projects.py` | 16 | #3600 | #3600 #3497 #3276 #3508 #3560 #3401 #3601 #3615 #3632 #3439 #3455 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/adequacy/fmea_sweep_runner.py` | 16 | #3301 | #3301 #3276 #3317 #3390 #3437 #3343 #3391 #3455 #3238 #3243 #3231 #3157 #3335 #3392 #3625 #3647 |
| `pypsa-gui/backend/services/adequacy/joint_ends.py` | 16 | #3301 | #3301 #3314 #3328 #3331 #3497 #3508 #3560 #3401 #3447 #3269 #3439 #3455 #3238 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/finance/case.py` | 16 | #3272 | #3272 #3336 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3439 #3455 #3238 #3243 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/finance/report.py` | 16 | #3605 | #3605 #3272 #3336 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3416 #3455 #3238 #3243 #3231 #3335 |
| `pypsa-gui/backend/services/run_evidence.py` | 16 | #3497 | #3497 #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3335 |
| `pypsa-gui/backend/smoke/check_bundle.py` | 16 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3617 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `pypsa-gui/backend/smoke/qa_e2e.py` | 16 | #3497 | #3497 #3304 #3317 #3390 #3437 #3343 #3391 #3508 #3401 #3439 #3455 #3238 #3385 #3404 #3231 #3335 |
| `pypsa-gui/frontend/src/pages/islandWords.ts` | 16 | #3600 | #3600 #3602 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3594 #3439 #3455 #3238 #3243 #3385 #3404 |
| `pypsa-gui/frontend/src/pages/results/RamSummary.tsx` | 16 | #3497 | #3497 #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 |
| `pypsa-gui/frontend/src/pages/results/assumedData.ts` | 16 | #3497 | #3497 #3276 #3317 #3390 #3437 #3508 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 #3656 |
| `gridspine/drivers/freshness.py` | 15 | #3383 | #3306 #3383 #3314 #3328 #3331 #3560 #3439 #3455 #3238 #3385 #3404 #3231 #3335 #3647 #3646 |
| `gridspine/producers/pypsa_nodal.py` | 15 | #3383 | #3383 #3314 #3328 #3331 #3276 #3560 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 |
| `gridspine/static/campus_invest.py` | 15 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3269 #3617 #3439 #3238 #3243 #3231 #3392 |
| `gridspine/static/campus_milp.py` | 15 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3617 #3439 #3455 #3238 #3243 #3231 #3392 |
| `gridspine/static/island_flow.py` | 15 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3617 #3439 #3455 #3238 #3243 #3385 #3404 |
| `gridspine/static/voltage_control.py` | 15 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3617 #3439 #3455 #3238 #3243 #3385 #3404 |
| `pypsa-gui/backend/project_templates/eh_datacenter/eh_template.json` | 15 | #3276 | #3276 #3317 #3390 #3437 #3401 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3335 #3656 |
| `pypsa-gui/backend/project_templates/eh_datacenter_staged/eh_template.json` | 15 | #3276 | #3276 #3317 #3390 #3437 #3401 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3335 #3656 |
| `pypsa-gui/backend/project_templates/eh_microgrid/eh_template.json` | 15 | #3276 | #3276 #3317 #3390 #3437 #3401 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3335 #3656 |
| `pypsa-gui/backend/project_templates/eh_microgrid_staged/eh_template.json` | 15 | #3276 | #3276 #3317 #3390 #3437 #3401 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3335 #3656 |
| `pypsa-gui/backend/routers/io.py` | 15 | #3383 | #3383 #3314 #3328 #3331 #3276 #3560 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 #3650 |
| `pypsa-gui/backend/services/adequacy/battery_relief.py` | 15 | #3301 | #3301 #3600 #3602 #3314 #3328 #3331 #3497 #3324 #3508 #3401 #3547 #3238 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/adequacy/occurrence.py` | 15 | #3301 | #3301 #3600 #3602 #3473 #3276 #3317 #3390 #3437 #3547 #3238 #3243 #3231 #3335 #3392 #3656 |
| `pypsa-gui/backend/services/adequacy/private_study.py` | 15 | #3301 | #3301 #3314 #3328 #3331 #3497 #3508 #3170 #3560 #3401 #3447 #3269 #3439 #3238 #3231 #3186 |
| `pypsa-gui/backend/services/adequacy/verdict_line.py` | 15 | #3497 | #3497 #3276 #3324 #3317 #3390 #3437 #3508 #3401 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `pypsa-gui/backend/services/equipment_schedule.py` | 15 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3269 #3617 #3439 #3455 #3238 #3243 #3231 #3392 |
| `pypsa-gui/backend/services/finance/engine.py` | 15 | #3276 | #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `pypsa-gui/backend/services/reports/chapters.py` | 15 | #3272 | #3272 #3336 #3276 #3401 #3430 #3296 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3157 #3392 |
| `pypsa-gui/backend/services/results/baseline.py` | 15 | #3560 | #3560 #3401 #3447 #3547 #3430 #3269 #3416 #3439 #3455 #3238 #3385 #3404 #3231 #3335 #3635 |
| `pypsa-gui/frontend/src/pages/Results.tsx` | 15 | #3600 | #3600 #3602 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3416 #3594 #3238 #3243 #3231 #3392 |
| `pypsa-gui/frontend/src/pages/results/SummaryTab.tsx` | 15 | #3315 | #3315 #3327 #3276 #3317 #3390 #3437 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 #3647 |
| `pypsa-gui/frontend/src/pages/results/investment/projectFlagKeys.json` | 15 | #3276 | #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 |
| `gridspine/drivers/status.py` | 14 | #3383 | #3306 #3383 #3314 #3328 #3331 #3560 #3439 #3455 #3238 #3385 #3404 #3231 #3647 #3646 |
| `gridspine/schema/switches.py` | 14 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3617 #3455 #3238 #3243 #3231 #3392 |
| `gridspine/static/campus_flow.py` | 14 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3617 #3455 #3238 #3243 #3231 #3392 |
| `gridspine/static/harmonic_scan.py` | 14 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3617 #3439 #3238 #3243 #3231 #3392 |
| `gridspine/static/switches.py` | 14 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3617 #3455 #3238 #3243 #3231 #3392 |
| `pypsa-gui/backend/harness/prompts/adequacy_guide.md` | 14 | #3497 | #3497 #3317 #3390 #3437 #3343 #3391 #3508 #3439 #3455 #3238 #3385 #3404 #3231 #3335 |
| `pypsa-gui/backend/main.py` | 14 | #3608 | #3607 #3608 #3613 #3276 #3560 #3401 #3615 #3632 #3439 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/routers/simulation.py` | 14 | #3602 | #3602 #3276 #3547 #3601 #3615 #3632 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `pypsa-gui/backend/services/adequacy/archetypes.py` | 14 | #3276 | #3276 #3317 #3390 #3437 #3343 #3391 #3401 #3238 #3243 #3385 #3404 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/adequacy/assumed_ranges.py` | 14 | #3497 | #3497 #3276 #3317 #3390 #3437 #3508 #3238 #3243 #3385 #3404 #3231 #3335 #3392 #3656 |
| `pypsa-gui/backend/services/adequacy/grid_connection.py` | 14 | #3301 | #3301 #3600 #3602 #3314 #3328 #3331 #3497 #3508 #3547 #3439 #3238 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/adequacy/levers.py` | 14 | #3276 | #3276 #3317 #3390 #3437 #3343 #3391 #3170 #3416 #3439 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/adequacy/portfolio.py` | 14 | #3276 | #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3439 #3455 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/adequacy/scope_statements.py` | 14 | #3301 | #3301 #3314 #3328 #3331 #3497 #3508 #3560 #3401 #3447 #3269 #3238 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/adequacy/sweep.py` | 14 | #3301 | #3301 #3276 #3317 #3390 #3437 #3170 #3430 #3238 #3243 #3231 #3335 #3392 #3656 #3647 |
| `pypsa-gui/backend/services/asset_schema/attrs_doc.py` | 14 | #3276 | #3276 #3317 #3390 #3437 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 #3656 |
| `pypsa-gui/backend/services/asset_schema/catalogue.ids.txt` | 14 | #3276 | #3276 #3317 #3390 #3437 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 #3656 |
| `pypsa-gui/backend/services/asset_schema/entries.py` | 14 | #3276 | #3276 #3317 #3390 #3437 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 #3656 |
| `pypsa-gui/backend/services/asset_schema/fields.py` | 14 | #3276 | #3276 #3317 #3390 #3437 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 #3656 |
| `pypsa-gui/backend/services/commercial/lp_bindings.py` | 14 | #3315 | #3315 #3327 #3276 #3401 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 #3620 #3647 |
| `pypsa-gui/backend/services/dc_architecture.py` | 14 | #3276 | #3276 #3317 #3390 #3437 #3343 #3391 #3560 #3401 #3238 #3243 #3231 #3186 #3335 #3392 |
| `pypsa-gui/backend/services/finance/cashflow.py` | 14 | #3276 | #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3439 #3455 #3238 #3243 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/gridspine_service.py` | 14 | #3383 | #3383 #3314 #3328 #3331 #3276 #3560 #3401 #3439 #3455 #3238 #3243 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/solver/assumptions.py` | 14 | #3383 | #3383 #3314 #3328 #3331 #3276 #3170 #3560 #3439 #3455 #3238 #3243 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/solver/pcs_statcom.py` | 14 | #3383 | #3383 #3314 #3328 #3331 #3276 #3560 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `pypsa-gui/backend/services/study_state.py` | 14 | #3276 | #3276 #3317 #3390 #3437 #3401 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 |
| `pypsa-gui/frontend/src/catalogue/modelNames.generated.json` | 14 | #3276 | #3276 #3317 #3390 #3437 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 #3656 |
| `pypsa-gui/frontend/src/pages/CampusInvestmentSection.tsx` | 14 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3269 #3617 #3439 #3455 #3238 #3243 #3231 |
| `pypsa-gui/frontend/src/pages/hubDesign/ChaptersSection.tsx` | 14 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3617 #3455 #3238 #3243 #3385 #3404 #3335 |
| `pypsa-gui/frontend/src/pages/hubDesign/cards/BackupInputs.tsx` | 14 | #3600 | #3600 #3602 #3560 #3401 #3447 #3547 #3430 #3269 #3594 #3439 #3455 #3238 #3385 #3404 |
| `pypsa-gui/frontend/src/pages/results/equipmentSchedule.tsx` | 14 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3617 #3439 #3455 #3238 #3243 #3231 #3392 |
| `pypsa-gui/frontend/src/pages/results/investment/businessCaseReport.ts` | 14 | #3560 | #3560 #3401 #3447 #3547 #3430 #3269 #3439 #3455 #3238 #3385 #3404 #3231 #3335 #3620 |
| `pypsa-gui/frontend/src/test/fixtures/assetSchema.json` | 14 | #3276 | #3276 #3317 #3390 #3437 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 #3656 |
| `gridspine/producers/service_years.py` | 13 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3314 #3328 #3331 #3560 #3617 #3455 |
| `pypsa-gui/backend/harness/run_loops.py` | 13 | #3301 | #3301 #3314 #3328 #3331 #3497 #3508 #3560 #3401 #3447 #3269 #3439 #3238 #3231 |
| `pypsa-gui/backend/project_templates/eh_site.py` | 13 | #3276 | #3276 #3317 #3390 #3437 #3439 #3455 #3238 #3243 #3385 #3404 #3157 #3335 #3656 |
| `pypsa-gui/backend/services/adequacy/dtc.py` | 13 | #3276 | #3276 #3317 #3390 #3437 #3343 #3391 #3170 #3455 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/commercial/billing.py` | 13 | #3315 | #3315 #3327 #3383 #3314 #3328 #3331 #3560 #3439 #3455 #3238 #3385 #3404 #3647 |
| `pypsa-gui/backend/services/finance/business_case.py` | 13 | #3276 | #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3439 #3455 #3238 #3243 #3385 #3404 |
| `pypsa-gui/backend/services/integrated_design/words.py` | 13 | #3301 | #3301 #3600 #3602 #3276 #3560 #3401 #3547 #3439 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/network_crud.py` | 13 | #3276 | #3276 #3317 #3390 #3437 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/results/asset_economics.py` | 13 | #3383 | #3383 #3314 #3328 #3331 #3276 #3560 #3439 #3455 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/solver/adequacy.py` | 13 | #3276 | #3276 #3317 #3390 #3437 #3343 #3391 #3439 #3455 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/solver/firm_power.py` | 13 | #3276 | #3276 #3317 #3390 #3437 #3343 #3391 #3439 #3455 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/smoke/accept_harness_pilot.py` | 13 | #3301 | #3301 #3314 #3328 #3331 #3497 #3508 #3560 #3401 #3447 #3269 #3385 #3404 #3656 |
| `pypsa-gui/frontend/src/components/runMonitor/RunMonitor.tsx` | 13 | #3301 | #3301 #3314 #3328 #3331 #3497 #3276 #3508 #3560 #3401 #3447 #3269 #3243 #3656 |
| `pypsa-gui/frontend/src/pages/campusFileForm.ts` | 13 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3617 #3238 #3243 #3231 #3392 |
| `pypsa-gui/frontend/src/pages/hubDesign/cards/PlantResult.tsx` | 13 | #3276 | #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3455 #3238 #3243 #3385 #3404 #3628 |
| `pypsa-gui/frontend/src/pages/results/EquipmentScheduleTab.tsx` | 13 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3617 #3439 #3455 #3238 #3243 #3231 |
| `pypsa-gui/backend/harness/campus_cards.py` | 12 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3617 #3439 #3238 #3243 #3231 |
| `pypsa-gui/backend/routers/integrated_design.py` | 12 | #3301 | #3301 #3600 #3602 #3276 #3401 #3547 #3439 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/adequacy/activity.py` | 12 | #3383 | #3383 #3314 #3328 #3331 #3276 #3560 #3439 #3455 #3238 #3243 #3231 #3392 |
| `pypsa-gui/backend/services/adequacy/frontier_loop_runner.py` | 12 | #3276 | #3276 #3317 #3390 #3437 #3343 #3391 #3416 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/adequacy/process_loss.py` | 12 | #3276 | #3276 #3317 #3390 #3437 #3343 #3391 #3430 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/commercial/cost_rows.py` | 12 | #3315 | #3315 #3327 #3276 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 #3647 |
| `pypsa-gui/backend/services/excel_workbook.py` | 12 | #3276 | #3276 #3560 #3401 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 #3650 |
| `pypsa-gui/backend/services/project_contents.py` | 12 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3401 #3617 #3455 #3243 |
| `pypsa-gui/backend/services/results_workbook/business_case.py` | 12 | #3276 | #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3439 #3455 #3238 #3243 #3231 |
| `pypsa-gui/backend/services/run_profiles.py` | 12 | #3276 | #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3439 #3238 #3243 #3231 #3273 |
| `pypsa-gui/backend/services/solver/periodized_costs.py` | 12 | #3383 | #3383 #3314 #3328 #3331 #3276 #3560 #3439 #3455 #3238 #3243 #3231 #3392 |
| `pypsa-gui/backend/services/solver/pf_seed.py` | 12 | #3383 | #3383 #3314 #3328 #3331 #3276 #3560 #3601 #3615 #3632 #3238 #3243 #3231 |
| `pypsa-gui/frontend/src/api/front.ts` | 12 | #3276 | #3276 #3317 #3390 #3437 #3170 #3439 #3238 #3243 #3231 #3157 #3335 #3392 |
| `pypsa-gui/frontend/src/pages/results/AssumedDataLines.tsx` | 12 | #3497 | #3497 #3276 #3317 #3390 #3437 #3508 #3238 #3243 #3231 #3335 #3392 #3656 |
| `pypsa-gui/frontend/src/pages/results/front/FrontView.tsx` | 12 | #3276 | #3276 #3317 #3390 #3437 #3170 #3439 #3238 #3243 #3231 #3157 #3335 #3392 |
| `gridspine/static/ssti_uif.py` | 11 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3617 #3238 #3243 |
| `gridspine/templates/data/campus_assets.yaml` | 11 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3617 #3243 #3231 #3392 |
| `pypsa-gui/backend/models/process_unit.py` | 11 | #3276 | #3276 #3390 #3437 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `pypsa-gui/backend/project_templates/eh_ammonia_staged/eh_template.json` | 11 | #3605 | #3605 #3276 #3317 #3390 #3437 #3416 #3243 #3231 #3157 #3335 #3656 |
| `pypsa-gui/backend/project_templates/eh_ipp_hybrid/eh_template.json` | 11 | #3276 | #3276 #3317 #3390 #3437 #3238 #3243 #3231 #3157 #3335 #3392 #3656 |
| `pypsa-gui/backend/services/ac_pf_service.py` | 11 | #3276 | #3276 #3601 #3615 #3632 #3439 #3455 #3238 #3243 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/adequacy/enough_draws.py` | 11 | #3497 | #3497 #3317 #3390 #3437 #3343 #3391 #3508 #3385 #3404 #3335 #3656 |
| `pypsa-gui/backend/services/adequacy/front_words.py` | 11 | #3276 | #3276 #3317 #3390 #3437 #3439 #3238 #3243 #3231 #3157 #3335 #3392 |
| `pypsa-gui/backend/services/adequacy/run_up.py` | 11 | #3314 | #3314 #3328 #3331 #3497 #3324 #3343 #3391 #3508 #3385 #3404 #3656 |
| `pypsa-gui/backend/services/adequacy/site_shortfall.py` | 11 | #3301 | #3301 #3314 #3328 #3331 #3497 #3508 #3560 #3401 #3447 #3269 #3656 |
| `pypsa-gui/backend/services/adequacy/stress_bundle.py` | 11 | #3276 | #3276 #3317 #3390 #3437 #3343 #3391 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/dc_energization_timeline.py` | 11 | #3383 | #3383 #3314 #3328 #3331 #3276 #3560 #3455 #3238 #3243 #3231 #3392 |
| `pypsa-gui/backend/services/finance/investment_case_runner.py` | 11 | #3276 | #3276 #3401 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 #3628 |
| `pypsa-gui/backend/services/finance/revenue_streams.py` | 11 | #3560 | #3560 #3401 #3447 #3547 #3430 #3269 #3439 #3455 #3238 #3385 #3404 |
| `pypsa-gui/backend/services/results_workbook/__init__.py` | 11 | #3600 | #3600 #3602 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3594 #3243 |
| `pypsa-gui/backend/services/solver/battery_wear.py` | 11 | #3383 | #3383 #3314 #3328 #3331 #3276 #3560 #3455 #3238 #3243 #3231 #3392 |
| `pypsa-gui/backend/services/solver/envelope_floors.py` | 11 | #3383 | #3383 #3314 #3328 #3331 #3560 #3439 #3455 #3238 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/solver/margin_batteries.py` | 11 | #3383 | #3383 #3314 #3328 #3331 #3560 #3439 #3455 #3238 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/solver/reserve_products.py` | 11 | #3276 | #3276 #3317 #3390 #3437 #3343 #3391 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/frontend/src/api/integratedDesign.ts` | 11 | #3301 | #3301 #3600 #3602 #3276 #3547 #3439 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/frontend/src/layout/PropertiesPanel.tsx` | 11 | #3276 | #3276 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 #3629 #3650 |
| `pypsa-gui/frontend/src/pages/GridspinePanel.tsx` | 11 | #3560 | #3306 #3560 #3401 #3439 #3455 #3238 #3385 #3404 #3231 #3647 #3646 |
| `pypsa-gui/frontend/src/pages/results/LoopNotStarted.tsx` | 11 | #3301 | #3301 #3314 #3328 #3331 #3497 #3508 #3560 #3401 #3447 #3269 #3656 |
| `pypsa-gui/frontend/src/pages/results/ReserveMarginPanel.tsx` | 11 | #3276 | #3276 #3317 #3390 #3437 #3439 #3455 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/frontend/src/pages/results/investment/investmentCaseNeeds.json` | 11 | #3276 | #3276 #3416 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 #3628 |
| `gridspine/handoff/campus_bundle.py` | 10 | #3276 | #3276 #3439 #3448 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `gridspine/handoff/psse_pack.py` | 10 | #3276 | #3276 #3439 #3448 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `gridspine/static/campus_taps.py` | 10 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3617 #3243 |
| `gridspine/static/governor.py` | 10 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3617 #3243 |
| `pypsa-gui/backend/harness/loop.py` | 10 | #3276 | #3276 #3560 #3401 #3439 #3238 #3243 #3231 #3619 #3644 #3638 |
| `pypsa-gui/backend/project_templates/eh_h2_hub_staged/eh_template.json` | 10 | #3276 | #3276 #3317 #3390 #3437 #3401 #3243 #3231 #3157 #3335 #3656 |
| `pypsa-gui/backend/project_templates/eh_ipp.py` | 10 | #3276 | #3276 #3317 #3390 #3437 #3238 #3243 #3231 #3335 #3392 #3656 |
| `pypsa-gui/backend/services/adequacy/hub_parts.py` | 10 | #3497 | #3497 #3343 #3391 #3508 #3439 #3455 #3238 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/adequacy/stress.py` | 10 | #3276 | #3276 #3317 #3390 #3437 #3238 #3243 #3231 #3335 #3392 #3656 |
| `pypsa-gui/backend/services/figure_words.json` | 10 | #3276 | #3276 #3401 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `pypsa-gui/backend/services/finance/added_energy.py` | 10 | #3276 | #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3238 #3243 #3231 |
| `pypsa-gui/backend/services/ic_sensitivity.py` | 10 | #3276 | #3276 #3416 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3335 |
| `pypsa-gui/backend/services/integrated_design/candidates.py` | 10 | #3301 | #3301 #3600 #3602 #3276 #3401 #3547 #3243 #3231 #3392 #3656 |
| `pypsa-gui/backend/services/load_reactive.py` | 10 | #3497 | #3497 #3276 #3508 #3439 #3455 #3238 #3243 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/period_utils.py` | 10 | #3383 | #3383 #3314 #3328 #3331 #3560 #3439 #3455 #3238 #3231 #3637 |
| `pypsa-gui/backend/services/provenance_graph/eh_study.py` | 10 | #3497 | #3497 #3276 #3343 #3391 #3508 #3243 #3385 #3404 #3231 #3186 |
| `pypsa-gui/backend/services/results/stored_flow.py` | 10 | #3276 | #3276 #3615 #3632 #3439 #3455 #3238 #3243 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/solver/contingency_dispatch.py` | 10 | #3276 | #3276 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 #3637 |
| `pypsa-gui/backend/services/solver/cut_origin.py` | 10 | #3600 | #3600 #3602 #3560 #3401 #3447 #3547 #3430 #3269 #3594 #3635 |
| `pypsa-gui/backend/services/year_basis.py` | 10 | #3301 | #3301 #3600 #3602 #3276 #3547 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/frontend/src/api/assumedRanges.ts` | 10 | #3276 | #3276 #3317 #3390 #3437 #3238 #3243 #3231 #3335 #3392 #3656 |
| `pypsa-gui/frontend/src/catalogue/CatalogueField.tsx` | 10 | #3276 | #3276 #3317 #3390 #3437 #3439 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/frontend/src/components/ChatLaunchGreeting.tsx` | 10 | #3276 | #3276 #3317 #3390 #3437 #3439 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/frontend/src/components/StageGoalList.tsx` | 10 | #3497 | #3497 #3276 #3508 #3401 #3238 #3243 #3385 #3404 #3231 #3392 |
| `pypsa-gui/frontend/src/layout/AppHeader.tsx` | 10 | #3276 | #3276 #3560 #3401 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `pypsa-gui/frontend/src/layout/properties/AssumedRangeNote.tsx` | 10 | #3276 | #3276 #3317 #3390 #3437 #3238 #3243 #3231 #3335 #3392 #3656 |
| `pypsa-gui/frontend/src/pages/results/LoopDrawing.tsx` | 10 | #3497 | #3497 #3317 #3390 #3437 #3343 #3391 #3508 #3385 #3404 #3335 |
| `pypsa-gui/frontend/src/utils/correctedStudy.ts` | 10 | #3276 | #3276 #3304 #3317 #3390 #3437 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/frontend/src/utils/stageGoal.ts` | 10 | #3497 | #3497 #3276 #3508 #3439 #3238 #3243 #3385 #3404 #3231 #3392 |
| `gridspine/handoff/emt_network.py` | 9 | #3276 | #3276 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `gridspine/handoff/emt_pack.py` | 9 | #3276 | #3276 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `gridspine/templates/campus_assets.py` | 9 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3617 #3243 |
| `pypsa-gui/backend/harness/catalogue_tools/lv08_bcampus.py` | 9 | #3276 | #3276 #3594 #3439 #3455 #3238 #3243 #3385 #3404 #3231 |
| `pypsa-gui/backend/harness/copt_calculations.py` | 9 | #3276 | #3276 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `pypsa-gui/backend/project_templates/eh_h2_hub/eh_template.json` | 9 | #3276 | #3276 #3317 #3390 #3437 #3243 #3231 #3157 #3335 #3656 |
| `pypsa-gui/backend/project_templates/eh_microgrid/island_config.json` | 9 | #3600 | #3600 #3602 #3560 #3401 #3447 #3547 #3430 #3269 #3594 |
| `pypsa-gui/backend/project_templates/eh_microgrid_staged/island_config.json` | 9 | #3600 | #3600 #3602 #3560 #3401 #3447 #3547 #3430 #3269 #3594 |
| `pypsa-gui/backend/routers/study_chain.py` | 9 | #3276 | #3276 #3401 #3439 #3455 #3238 #3243 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/adequacy/bop.py` | 9 | #3473 | #3473 #3317 #3390 #3437 #3455 #3238 #3157 #3335 #3656 |
| `pypsa-gui/backend/services/adequacy/connected.py` | 9 | #3301 | #3301 #3600 #3602 #3314 #3328 #3331 #3547 #3385 #3404 |
| `pypsa-gui/backend/services/adequacy/eh_columns.py` | 9 | #3276 | #3276 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `pypsa-gui/backend/services/adequacy/fuel_source.py` | 9 | #3600 | #3600 #3602 #3560 #3401 #3447 #3547 #3430 #3269 #3594 |
| `pypsa-gui/backend/services/adequacy/island_survival.py` | 9 | #3276 | #3276 #3408 #3439 #3455 #3238 #3243 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/adequacy/ram_inputs.py` | 9 | #3497 | #3497 #3343 #3391 #3508 #3455 #3385 #3404 #3335 #3625 |
| `pypsa-gui/backend/services/adequacy/report.py` | 9 | #3301 | #3301 #3276 #3439 #3455 #3238 #3243 #3231 #3392 #3647 |
| `pypsa-gui/backend/services/asset_schema/guide/generator.bad_case_failures_a_year.md` | 9 | #3276 | #3276 #3317 #3390 #3437 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/asset_schema/guide/generator.bad_case_hours_to_repair.md` | 9 | #3276 | #3276 #3317 #3390 #3437 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/asset_schema/guide/generator.good_case_failures_a_year.md` | 9 | #3276 | #3276 #3317 #3390 #3437 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/asset_schema/guide/generator.good_case_hours_to_repair.md` | 9 | #3276 | #3276 #3317 #3390 #3437 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/asset_schema/guide/generator.without_failure_data_assume.md` | 9 | #3276 | #3276 #3317 #3390 #3437 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/asset_schema/guide/link.bad_case_failures_a_year.md` | 9 | #3276 | #3276 #3317 #3390 #3437 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/asset_schema/guide/link.bad_case_hours_to_repair.md` | 9 | #3276 | #3276 #3317 #3390 #3437 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/asset_schema/guide/link.good_case_failures_a_year.md` | 9 | #3276 | #3276 #3317 #3390 #3437 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/asset_schema/guide/link.good_case_hours_to_repair.md` | 9 | #3276 | #3276 #3317 #3390 #3437 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/asset_schema/guide/link.without_failure_data_assume.md` | 9 | #3276 | #3276 #3317 #3390 #3437 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/asset_schema/guide/storage_unit.bad_case_failures_a_year.md` | 9 | #3276 | #3276 #3317 #3390 #3437 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/asset_schema/guide/storage_unit.bad_case_hours_to_repair.md` | 9 | #3276 | #3276 #3317 #3390 #3437 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/asset_schema/guide/storage_unit.good_case_failures_a_year.md` | 9 | #3276 | #3276 #3317 #3390 #3437 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/asset_schema/guide/storage_unit.good_case_hours_to_repair.md` | 9 | #3276 | #3276 #3317 #3390 #3437 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/asset_schema/guide/storage_unit.without_failure_data_assume.md` | 9 | #3276 | #3276 #3317 #3390 #3437 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/asset_schema/guide/store.bad_case_failures_a_year.md` | 9 | #3276 | #3276 #3317 #3390 #3437 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/asset_schema/guide/store.bad_case_hours_to_repair.md` | 9 | #3276 | #3276 #3317 #3390 #3437 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/asset_schema/guide/store.good_case_failures_a_year.md` | 9 | #3276 | #3276 #3317 #3390 #3437 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/asset_schema/guide/store.good_case_hours_to_repair.md` | 9 | #3276 | #3276 #3317 #3390 #3437 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/asset_schema/guide/store.without_failure_data_assume.md` | 9 | #3276 | #3276 #3317 #3390 #3437 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/asset_schema/settings.py` | 9 | #3276 | #3276 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3634 |
| `pypsa-gui/backend/services/campus_island_tuning.py` | 9 | #3276 | #3276 #3296 #3439 #3455 #3238 #3243 #3385 #3404 #3635 |
| `pypsa-gui/backend/services/control_strategy_loss.py` | 9 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3617 #3594 |
| `pypsa-gui/backend/services/grid_compliance/tracker.py` | 9 | #3276 | #3276 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `pypsa-gui/backend/services/results/billing.py` | 9 | #3315 | #3315 #3327 #3401 #3439 #3455 #3238 #3385 #3404 #3647 |
| `pypsa-gui/backend/services/results/value_flows.py` | 9 | #3315 | #3315 #3327 #3401 #3439 #3455 #3238 #3385 #3404 #3647 |
| `pypsa-gui/backend/services/solver/capex_budget.py` | 9 | #3383 | #3383 #3314 #3328 #3331 #3560 #3455 #3238 #3231 #3335 |
| `pypsa-gui/backend/services/solver/held_reserves.py` | 9 | #3600 | #3600 #3602 #3560 #3401 #3447 #3547 #3430 #3269 #3594 |
| `pypsa-gui/backend/services/solver/inactive_parts.py` | 9 | #3276 | #3276 #3601 #3615 #3632 #3439 #3238 #3243 #3231 #3392 |
| `pypsa-gui/backend/services/solver/open_branches.py` | 9 | #3383 | #3383 #3314 #3328 #3331 #3560 #3408 #3455 #3238 #3231 |
| `pypsa-gui/backend/services/study_chain/__init__.py` | 9 | #3276 | #3276 #3560 #3401 #3439 #3455 #3238 #3243 #3385 #3404 |
| `pypsa-gui/frontend/src/api/assetSchema.ts` | 9 | #3437 | #3437 #3439 #3455 #3238 #3385 #3404 #3231 #3629 #3650 |
| `pypsa-gui/frontend/src/api/gridspine.ts` | 9 | #3439 | #3306 #3439 #3455 #3238 #3385 #3404 #3231 #3647 #3646 |
| `pypsa-gui/frontend/src/components/FrequencyCutsNote.tsx` | 9 | #3600 | #3600 #3602 #3560 #3401 #3447 #3547 #3430 #3269 #3594 |
| `pypsa-gui/frontend/src/layout/properties/AssetFields.tsx` | 9 | #3276 | #3276 #3317 #3390 #3437 #3238 #3243 #3231 #3335 #3392 |
| `pypsa-gui/frontend/src/pages/campusRunProgress.ts` | 9 | #3276 | #3276 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `pypsa-gui/frontend/src/pages/results/CapacityExpansion.tsx` | 9 | #3276 | #3276 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `pypsa-gui/frontend/src/pages/results/IntegratedDesignTab.tsx` | 9 | #3301 | #3301 #3600 #3602 #3276 #3547 #3243 #3231 #3335 #3392 |
| `pypsa-gui/frontend/src/pages/results/investment/cellLife.tsx` | 9 | #3276 | #3276 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `.github/workflows/test.yaml` | 8 | #3276 | #3603 #3609 #3276 #3238 #3243 #3231 #3647 #3646 |
| `gridspine/handoff/raw_writer.py` | 8 | #3276 | #3276 #3439 #3455 #3238 #3243 #3385 #3404 #3231 |
| `gridspine/ingest/load_pf.py` | 8 | #3276 | #3276 #3439 #3455 #3238 #3243 #3385 #3404 #3231 |
| `gridspine/static/branch_years.py` | 8 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3617 |
| `gridspine/static/loadflow.py` | 8 | #3276 | #3306 #3276 #3238 #3243 #3231 #3392 #3647 #3646 |
| `gridspine/static/separation.py` | 8 | #3383 | #3383 #3606 #3604 #3224 #3256 #3272 #3336 #3617 |
| `pypsa-gui/backend/harness/system_cost_calculations.py` | 8 | #3315 | #3315 #3327 #3276 #3238 #3243 #3231 #3392 #3647 |
| `pypsa-gui/backend/routers/reports.py` | 8 | #3276 | #3276 #3401 #3439 #3455 #3238 #3243 #3385 #3404 |
| `pypsa-gui/backend/services/adequacy/common_cause.py` | 8 | #3473 | #3473 #3276 #3390 #3437 #3391 #3279 #3243 #3231 |
| `pypsa-gui/backend/services/adequacy/eh_readiness.py` | 8 | #3473 | #3473 #3276 #3317 #3390 #3437 #3416 #3243 #3656 |
| `pypsa-gui/backend/services/adequacy/island_config.py` | 8 | #3560 | #3560 #3401 #3439 #3455 #3238 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/adequacy/joint_outages.py` | 8 | #3497 | #3497 #3324 #3343 #3391 #3508 #3385 #3404 #3656 |
| `pypsa-gui/backend/services/adequacy/plant_chain.py` | 8 | #3497 | #3497 #3508 #3439 #3455 #3238 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/adequacy/product_system.py` | 8 | #3439 | #3439 #3455 #3238 #3385 #3404 #3631 #3231 #3625 |
| `pypsa-gui/backend/services/asset_results/compute.py` | 8 | #3276 | #3276 #3615 #3632 #3439 #3238 #3243 #3231 #3392 |
| `pypsa-gui/backend/services/asset_results/service.py` | 8 | #3383 | #3383 #3314 #3328 #3331 #3276 #3560 #3455 #3243 |
| `pypsa-gui/backend/services/asset_schema/ranges.py` | 8 | #3276 | #3276 #3455 #3238 #3243 #3385 #3404 #3231 #3392 |
| `pypsa-gui/backend/services/chat_dispatchers/campus_electrical.py` | 8 | #3276 | #3276 #3439 #3455 #3238 #3243 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/chat_dispatchers/lv08_bcampus.py` | 8 | #3276 | #3276 #3439 #3455 #3238 #3243 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/commercial/connection.py` | 8 | #3383 | #3383 #3314 #3328 #3331 #3276 #3560 #3455 #3243 |
| `pypsa-gui/backend/services/grid_compliance/ssti_source.py` | 8 | #3276 | #3276 #3560 #3401 #3439 #3238 #3243 #3231 #3392 |
| `pypsa-gui/backend/services/integrated_design/normal_operation.py` | 8 | #3301 | #3301 #3600 #3602 #3560 #3401 #3547 #3408 #3635 |
| `pypsa-gui/backend/services/provenance_graph/runs.py` | 8 | #3276 | #3276 #3439 #3455 #3238 #3243 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/results/cfe_score.py` | 8 | #3276 | #3276 #3401 #3439 #3455 #3238 #3243 #3385 #3404 |
| `pypsa-gui/backend/services/results/plausibility.py` | 8 | #3383 | #3383 #3314 #3328 #3331 #3560 #3439 #3455 #3238 |
| `pypsa-gui/backend/services/results_workbook/views_adequacy.py` | 8 | #3304 | #3304 #3439 #3455 #3238 #3385 #3404 #3231 #3157 |
| `pypsa-gui/backend/services/run_envelope.py` | 8 | #3276 | #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3243 |
| `pypsa-gui/backend/services/solve_queue.py` | 8 | #3276 | #3276 #3560 #3401 #3455 #3243 #3231 #3335 #3392 |
| `pypsa-gui/backend/services/solver/pf_parts.py` | 8 | #3276 | #3276 #3601 #3615 #3632 #3455 #3238 #3243 #3231 |
| `pypsa-gui/backend/services/solver/process_uc.py` | 8 | #3276 | #3276 #3170 #3416 #3439 #3238 #3243 #3231 #3335 |
| `pypsa-gui/backend/services/study_chain/feedback_store.py` | 8 | #3276 | #3276 #3401 #3439 #3455 #3238 #3243 #3231 #3643 |
| `pypsa-gui/backend/services/user_timeseries.py` | 8 | #3301 | #3301 #3602 #3560 #3401 #3447 #3547 #3269 #3335 |
| `pypsa-gui/backend/smoke/assistant_route_parity_declarations.d/claude-plant-of-several-units.json` | 8 | #3497 | #3497 #3508 #3439 #3455 #3238 #3385 #3404 #3231 |
| `pypsa-gui/frontend/scripts/template-journeys-lib.mjs` | 8 | #3614 | #3614 #3439 #3455 #3238 #3385 #3404 #3335 #3647 |
| `pypsa-gui/frontend/src/components/runMonitor/runWords.ts` | 8 | #3276 | #3276 #3439 #3455 #3238 #3243 #3385 #3404 #3157 |
| `pypsa-gui/frontend/src/pages/results/FmeaTab.tsx` | 8 | #3276 | #3276 #3304 #3439 #3455 #3238 #3243 #3231 #3157 |
| `pypsa-gui/frontend/src/pages/results/LoadPfNote.tsx` | 8 | #3276 | #3276 #3439 #3455 #3238 #3243 #3385 #3404 #3231 |
| `pypsa-gui/frontend/src/pages/results/investment/BusinessCaseRun.tsx` | 8 | #3276 | #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3243 |
| `pypsa-gui/frontend/src/pages/results/investment/businessCaseRowReasonCodes.json` | 8 | #3401 | #3401 #3439 #3455 #3238 #3385 #3404 #3231 #3620 |
