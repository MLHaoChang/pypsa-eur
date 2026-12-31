# Who may change which file

The tables are written by `tools/register.py` on 31 December 2026, 22:18 UTC. 3448 files are touched by more than one open pull request, 1127 of them code. All of them: `data/file-owners.tsv`.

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
| `pypsa-gui/backend/services/adequacy/grid_readiness.py` | 39 | #3301 | #3301 #3606 #3604 #3224 #3256 #3272 #3336 #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3560 #3401 #3447 #3547 #3430 #3269 #3296 #3617 #3594 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3186 #3273 #3335 #3392 #3744 #3690 #3668 |
| `pypsa-gui/backend/services/campus_electrical_service.py` | 39 | #3301 | #3301 #3606 #3604 #3224 #3256 #3272 #3336 #3314 #3328 #3331 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3408 #3296 #3617 #3615 #3632 #3594 #3439 #3448 #3455 #3238 #3243 #3385 #3404 #3231 #3186 #3392 #3744 #3743 #3739 #3690 #3668 #3635 |
| `pypsa-gui/backend/routers/results.py` | 36 | #3301 | #3301 #3272 #3336 #3497 #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3170 #3560 #3401 #3447 #3547 #3430 #3269 #3416 #3615 #3632 #3594 #3439 #3455 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3744 #3743 #3696 #3690 #3667 |
| `pypsa-gui/backend/routers/projects.py` | 32 | #3301 | #3301 #3497 #3276 #3508 #3401 #3601 #3615 #3632 #3439 #3455 #3243 #3231 #3186 #3335 #3744 #3743 #3731 #3720 #3715 #3713 #3700 #3696 #3694 #3693 #3691 #3690 #3682 #3678 #3677 #3671 #3668 #3663 |
| `pypsa-gui/backend/services/run_gates.py` | 31 | #3301 | #3301 #3314 #3328 #3331 #3497 #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3170 #3401 #3447 #3547 #3430 #3269 #3416 #3408 #3594 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3335 #3744 #3677 |
| `pypsa-gui/frontend/src/api/campusElectrical.ts` | 31 | #3301 | #3301 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3296 #3617 #3594 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3186 #3335 #3392 #3744 #3690 #3668 #3653 |
| `pypsa-gui/backend/services/adequacy/eh_study.py` | 30 | #3301 | #3301 #3314 #3328 #3331 #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3170 #3401 #3447 #3547 #3269 #3416 #3439 #3455 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/adequacy/mc.py` | 30 | #3301 | #3301 #3314 #3328 #3331 #3473 #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3279 #3401 #3447 #3547 #3269 #3439 #3455 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/adequacy/mc_loop_runner.py` | 30 | #3301 | #3301 #3314 #3328 #3331 #3473 #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3401 #3447 #3547 #3269 #3439 #3455 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3744 #3677 #3667 |
| `pypsa-gui/backend/services/solver/solve_rules.py` | 30 | #3315 | #3315 #3327 #3301 #3314 #3328 #3331 #3276 #3560 #3401 #3447 #3547 #3269 #3416 #3408 #3296 #3601 #3615 #3632 #3594 #3439 #3455 #3243 #3231 #3335 #3744 #3743 #3739 #3692 #3677 #3635 |
| `pypsa-gui/frontend/src/api/simulation.ts` | 30 | #3315 | #3315 #3327 #3301 #3473 #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3170 #3560 #3416 #3439 #3455 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3744 #3743 #3739 #3692 #3677 |
| `pypsa-gui/backend/services/campus_island_report.py` | 29 | #3301 | #3301 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3408 #3296 #3617 #3594 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3744 #3690 #3680 #3668 |
| `gridspine/drivers/campus_study.py` | 28 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3314 #3328 #3331 #3276 #3560 #3269 #3296 #3617 #3594 #3439 #3448 #3455 #3238 #3243 #3385 #3404 #3231 #3392 #3744 #3690 #3680 #3668 |
| `pypsa-gui/backend/harness/catalogue_tools/campus_electrical.py` | 28 | #3301 | #3301 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3296 #3617 #3594 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3186 #3744 #3690 #3668 |
| `pypsa-gui/backend/services/adequacy/coupling_loop_runner.py` | 28 | #3301 | #3301 #3314 #3328 #3331 #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3170 #3401 #3447 #3269 #3439 #3455 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/adequacy/eh_stages.py` | 28 | #3301 | #3301 #3314 #3328 #3331 #3473 #3497 #3276 #3304 #3390 #3437 #3343 #3391 #3508 #3279 #3401 #3447 #3547 #3269 #3439 #3455 #3243 #3385 #3404 #3231 #3335 #3743 #3739 #3677 |
| `pypsa-gui/backend/services/adequacy/margin_loop_runner.py` | 28 | #3301 | #3301 #3314 #3328 #3331 #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3170 #3401 #3447 #3269 #3439 #3455 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/integrated_design/inputs.py` | 28 | #3301 | #3301 #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3401 #3447 #3547 #3430 #3269 #3408 #3594 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3335 #3744 #3677 #3667 |
| `pypsa-gui/backend/services/adequacy/eh_review.py` | 27 | #3301 | #3301 #3314 #3328 #3331 #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3401 #3447 #3269 #3416 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3335 #3744 #3677 |
| `pypsa-gui/frontend/src/pages/hubDesign/cards/ResultsCard.tsx` | 27 | #3301 | #3301 #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3401 #3447 #3547 #3430 #3269 #3594 #3439 #3455 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/adequacy/link_supply.py` | 26 | #3301 | #3301 #3314 #3328 #3331 #3473 #3497 #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3279 #3401 #3447 #3547 #3269 #3439 #3455 #3243 #3385 #3404 #3231 #3157 #3335 |
| `pypsa-gui/backend/services/adequacy/range_text.py` | 26 | #3301 | #3301 #3314 #3328 #3331 #3497 #3276 #3324 #3317 #3390 #3437 #3508 #3401 #3447 #3269 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3335 #3744 #3743 #3739 #3677 |
| `pypsa-gui/backend/services/results/finance_case.py` | 26 | #3315 | #3315 #3327 #3272 #3336 #3314 #3328 #3331 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3416 #3439 #3455 #3243 #3385 #3404 #3231 #3628 #3743 #3739 #3692 #3690 |
| `pypsa-gui/backend/services/solver_service.py` | 26 | #3301 | #3301 #3314 #3328 #3331 #3276 #3170 #3560 #3401 #3447 #3547 #3430 #3269 #3416 #3601 #3615 #3632 #3594 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3335 #3667 |
| `pypsa-gui/backend/services/validation_service.py` | 26 | #3301 | #3301 #3314 #3328 #3331 #3473 #3276 #3317 #3390 #3437 #3401 #3447 #3547 #3269 #3601 #3615 #3632 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/chat_tools.py` | 25 | #3272 | #3272 #3336 #3276 #3317 #3390 #3437 #3560 #3401 #3447 #3547 #3430 #3269 #3416 #3632 #3439 #3243 #3231 #3335 #3629 #3690 #3668 #3665 #3650 #3642 #3640 |
| `pypsa-gui/backend/services/run_actions.py` | 25 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3408 #3296 #3617 #3594 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3743 #3739 #3690 #3668 #3667 #3635 |
| `pypsa-gui/frontend/src/pages/results/investment/financeModel.ts` | 25 | #3315 | #3315 #3327 #3605 #3272 #3336 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3416 #3439 #3455 #3243 #3385 #3404 #3231 #3335 #3628 #3743 #3739 #3692 #3690 |
| `pypsa-gui/backend/harness/edit_card_campus.py` | 24 | #3301 | #3301 #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3617 #3594 #3439 #3455 #3243 #3385 #3404 #3186 #3690 #3668 |
| `pypsa-gui/backend/models/schemas.py` | 24 | #3301 | #3301 #3276 #3317 #3390 #3437 #3401 #3447 #3547 #3430 #3269 #3416 #3594 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3335 #3629 #3744 #3677 #3650 |
| `pypsa-gui/backend/services/adequacy/engine_revision.py` | 24 | #3301 | #3301 #3314 #3328 #3331 #3497 #3276 #3304 #3317 #3390 #3437 #3343 #3391 #3508 #3547 #3439 #3455 #3243 #3385 #3404 #3231 #3335 #3743 #3739 #3677 |
| `pypsa-gui/backend/services/adequacy/range_certificate.py` | 24 | #3301 | #3301 #3314 #3328 #3331 #3497 #3276 #3324 #3317 #3390 #3437 #3508 #3401 #3447 #3269 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/flow_service.py` | 24 | #3301 | #3301 #3276 #3317 #3390 #3437 #3343 #3391 #3401 #3447 #3547 #3430 #3269 #3594 #3439 #3455 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/solver/island.py` | 24 | #3301 | #3301 #3276 #3170 #3560 #3401 #3447 #3547 #3430 #3269 #3408 #3296 #3594 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3744 #3743 #3739 #3667 #3635 |
| `pypsa-gui/frontend/src/pages/CampusElectricalPanel.tsx` | 24 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3390 #3437 #3560 #3269 #3296 #3617 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3392 #3744 #3690 #3668 |
| `gridspine/producers/campus.py` | 23 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3314 #3328 #3331 #3276 #3560 #3296 #3617 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3744 #3690 #3668 |
| `pypsa-gui/backend/services/adequacy/mc_zonal.py` | 23 | #3301 | #3301 #3314 #3328 #3331 #3473 #3497 #3304 #3324 #3390 #3437 #3343 #3391 #3508 #3279 #3401 #3447 #3547 #3269 #3439 #3455 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/campus_island_verdict.py` | 23 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3408 #3296 #3617 #3594 #3439 #3455 #3243 #3385 #3404 #3744 #3743 #3739 #3690 #3668 #3635 |
| `pypsa-gui/frontend/src/pages/CampusIslandSection.tsx` | 23 | #3301 | #3301 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3408 #3296 #3594 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3186 #3743 #3739 #3680 #3635 |
| `pypsa-gui/frontend/src/pages/results/EhReferenceDesignPanel.tsx` | 23 | #3301 | #3301 #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3401 #3416 #3439 #3455 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3744 #3677 |
| `pypsa-gui/frontend/src/pages/results/LoopPanel.tsx` | 23 | #3314 | #3314 #3328 #3331 #3497 #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3170 #3401 #3447 #3269 #3439 #3455 #3243 #3385 #3404 #3231 #3157 #3335 |
| `pypsa-gui/frontend/src/pages/results/MarginLoopPanel.tsx` | 23 | #3314 | #3314 #3328 #3331 #3497 #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3170 #3401 #3447 #3269 #3439 #3455 #3243 #3385 #3404 #3231 #3157 #3335 |
| `pypsa-gui/backend/harness/edit_card.py` | 22 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3497 #3276 #3343 #3391 #3508 #3560 #3617 #3243 #3385 #3404 #3231 #3743 #3739 #3690 #3668 #3648 |
| `pypsa-gui/backend/services/adequacy/critical_feeders.py` | 22 | #3314 | #3314 #3328 #3331 #3497 #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3401 #3447 #3269 #3439 #3455 #3243 #3385 #3404 #3231 #3157 #3335 |
| `pypsa-gui/backend/services/issue_titles.py` | 22 | #3314 | #3314 #3328 #3331 #3276 #3317 #3390 #3437 #3401 #3447 #3547 #3269 #3601 #3615 #3632 #3439 #3455 #3243 #3385 #3404 #3231 #3335 #3744 |
| `pypsa-gui/backend/services/solver/diagnostics.py` | 22 | #3301 | #3301 #3314 #3328 #3331 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3408 #3296 #3594 #3439 #3455 #3243 #3231 #3186 #3743 #3739 #3635 |
| `pypsa-gui/frontend/src/pages/results/McPanel.tsx` | 22 | #3301 | #3301 #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3401 #3439 #3455 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3744 #3677 |
| `pypsa-gui/frontend/src/pages/results/adequacy.tsx` | 22 | #3314 | #3314 #3328 #3331 #3473 #3497 #3276 #3304 #3317 #3390 #3437 #3508 #3401 #3447 #3269 #3439 #3455 #3243 #3385 #3404 #3231 #3157 #3335 |
| `gridspine/ingest/campus.py` | 21 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3269 #3296 #3617 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3744 #3690 #3668 |
| `pypsa-gui/backend/harness/docs/durable-tasks.md` | 21 | #3301 | #3301 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3408 #3296 #3594 #3439 #3455 #3243 #3385 #3404 #3186 #3335 #3743 #3739 #3635 |
| `pypsa-gui/backend/project_templates/eh_staged_hubs.py` | 21 | #3301 | #3301 #3276 #3317 #3390 #3437 #3401 #3447 #3547 #3430 #3269 #3594 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/routers/campus_electrical.py` | 21 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3401 #3617 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3335 #3690 #3668 #3653 |
| `pypsa-gui/backend/services/_project_write_rules.py` | 21 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3390 #3437 #3560 #3617 #3439 #3455 #3243 #3385 #3404 #3231 #3690 #3668 #3665 #3663 |
| `pypsa-gui/backend/services/adequacy/copt.py` | 21 | #3301 | #3301 #3473 #3276 #3304 #3317 #3390 #3437 #3343 #3391 #3279 #3547 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/adequacy/lole_verdict.py` | 21 | #3314 | #3314 #3328 #3331 #3497 #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3401 #3447 #3269 #3439 #3243 #3385 #3404 #3231 #3186 #3335 |
| `pypsa-gui/backend/services/adequacy/rare_outages.py` | 21 | #3301 | #3301 #3473 #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/adequacy/run_assumptions.py` | 21 | #3301 | #3301 #3473 #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/campus_island_cuts.py` | 21 | #3301 | #3301 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3408 #3296 #3594 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3743 #3739 #3635 |
| `pypsa-gui/backend/services/reports/evidence.py` | 21 | #3301 | #3301 #3497 #3276 #3324 #3343 #3391 #3508 #3401 #3447 #3547 #3430 #3269 #3594 #3455 #3243 #3385 #3404 #3231 #3157 #3186 #3335 |
| `pypsa-gui/frontend/src/api/types.ts` | 21 | #3301 | #3301 #3276 #3317 #3390 #3437 #3401 #3447 #3547 #3430 #3269 #3416 #3594 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3335 #3744 |
| `gridspine/static/campus_sc.py` | 20 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3296 #3617 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3744 #3690 #3668 |
| `gridspine/static/frequency.py` | 20 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3296 #3617 #3594 #3439 #3455 #3243 #3385 #3404 #3744 #3690 #3680 #3668 |
| `gridspine/static/island_flow.py` | 20 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3296 #3617 #3439 #3455 #3243 #3385 #3404 #3744 #3743 #3740 #3690 #3668 |
| `gridspine/static/island_hours.py` | 20 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3296 #3617 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3744 #3690 #3668 |
| `gridspine/static/island_sc.py` | 20 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3296 #3617 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3744 #3690 #3668 |
| `pypsa-gui/backend/routers/compare.py` | 20 | #3301 | #3301 #3276 #3317 #3390 #3437 #3401 #3447 #3547 #3430 #3269 #3594 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3335 #3667 |
| `pypsa-gui/backend/services/adequacy/demand.py` | 20 | #3301 | #3301 #3314 #3328 #3331 #3276 #3317 #3390 #3437 #3343 #3391 #3439 #3455 #3243 #3385 #3404 #3231 #3335 #3743 #3739 #3677 |
| `pypsa-gui/backend/services/flow_sections.py` | 20 | #3314 | #3314 #3328 #3331 #3276 #3317 #3390 #3437 #3401 #3447 #3547 #3269 #3601 #3615 #3632 #3439 #3455 #3243 #3231 #3335 #3744 |
| `pypsa-gui/backend/services/reports/network_chapters.py` | 20 | #3315 | #3315 #3327 #3301 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3615 #3632 #3594 #3243 #3231 #3186 #3335 #3743 #3739 #3692 |
| `pypsa-gui/frontend/src/pages/CampusFileForm.tsx` | 20 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3269 #3296 #3617 #3439 #3455 #3243 #3385 #3404 #3231 #3744 #3690 #3668 |
| `pypsa-gui/frontend/src/ui/contracts.ts` | 20 | #3744 | #3744 #3743 #3722 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 #3654 |
| `gridspine/handoff/test_battery.py` | 19 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3296 #3617 #3439 #3448 #3455 #3243 #3385 #3404 #3744 #3690 #3668 |
| `gridspine/static/campus_compliance.py` | 19 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3269 #3296 #3617 #3455 #3238 #3243 #3231 #3273 #3744 #3690 #3668 |
| `pypsa-gui/backend/harness/outcomes.py` | 19 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3314 #3328 #3331 #3276 #3560 #3617 #3455 #3243 #3231 #3335 #3690 #3668 #3650 |
| `pypsa-gui/backend/services/adequacy/elcc.py` | 19 | #3301 | #3301 #3497 #3304 #3317 #3390 #3437 #3343 #3391 #3508 #3279 #3439 #3455 #3385 #3404 #3231 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/adequacy/sizing_loop_runner.py` | 19 | #3276 | #3276 #3317 #3390 #3437 #3343 #3391 #3170 #3401 #3416 #3439 #3455 #3243 #3385 #3404 #3231 #3335 #3699 #3670 #3667 |
| `pypsa-gui/backend/services/results/baseline.py` | 19 | #3560 | #3560 #3401 #3447 #3547 #3430 #3269 #3416 #3408 #3296 #3439 #3455 #3385 #3404 #3231 #3335 #3743 #3739 #3695 #3635 |
| `pypsa-gui/backend/services/results_workbook/views_grid.py` | 19 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3269 #3296 #3617 #3439 #3455 #3243 #3231 #3392 #3744 #3690 #3668 |
| `pypsa-gui/frontend/scripts/template-journeys.mjs` | 19 | #3301 | #3301 #3497 #3276 #3317 #3390 #3437 #3508 #3401 #3416 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3335 #3744 #3677 |
| `pypsa-gui/frontend/src/index.css` | 19 | #3401 | #3401 #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 #3654 |
| `pypsa-gui/frontend/tsconfig.node.json` | 19 | #3629 | #3629 #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 #3654 |
| `gridspine/static/campus_invest.py` | 18 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3269 #3296 #3617 #3439 #3238 #3243 #3231 #3744 #3690 #3668 |
| `gridspine/static/campus_milp.py` | 18 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3296 #3617 #3439 #3455 #3238 #3243 #3231 #3744 #3690 #3668 |
| `gridspine/static/campus_reactive.py` | 18 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3269 #3296 #3617 #3455 #3243 #3231 #3273 #3744 #3690 #3668 |
| `gridspine/static/voltage_control.py` | 18 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3296 #3617 #3439 #3455 #3243 #3385 #3404 #3744 #3690 #3668 |
| `pypsa-gui/backend/project_templates/eh_concentrator_staged/eh_template.json` | 18 | #3301 | #3301 #3276 #3317 #3390 #3437 #3401 #3416 #3439 #3455 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/project_templates/eh_templates.py` | 18 | #3301 | #3301 #3276 #3317 #3390 #3437 #3401 #3439 #3455 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3744 #3692 #3677 |
| `pypsa-gui/backend/routers/network.py` | 18 | #3301 | #3301 #3276 #3317 #3390 #3437 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3335 #3629 #3744 #3677 #3668 #3650 |
| `pypsa-gui/backend/services/adequacy/coupling.py` | 18 | #3301 | #3301 #3497 #3317 #3390 #3437 #3343 #3391 #3508 #3170 #3439 #3455 #3385 #3404 #3231 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/adequacy/front.py` | 18 | #3497 | #3497 #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3401 #3416 #3439 #3455 #3243 #3385 #3404 #3231 #3157 #3335 |
| `pypsa-gui/backend/services/equipment_schedule.py` | 18 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3269 #3617 #3439 #3455 #3238 #3243 #3231 #3392 #3690 #3668 |
| `pypsa-gui/backend/services/grid_compliance/sources.py` | 18 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3314 #3328 #3331 #3276 #3560 #3617 #3439 #3243 #3231 #3392 #3690 #3668 |
| `pypsa-gui/backend/services/library/defaults_pack/README.md` | 18 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3617 #3439 #3455 #3243 #3385 #3404 #3231 #3627 #3690 #3668 |
| `pypsa-gui/backend/services/project_contents.py` | 18 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3401 #3296 #3617 #3455 #3243 #3744 #3690 #3668 #3665 #3663 |
| `pypsa-gui/frontend/package.json` | 18 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 #3654 |
| `pypsa-gui/frontend/src/layout/AppHeader.tsx` | 18 | #3276 | #3276 #3401 #3455 #3243 #3385 #3404 #3231 #3743 #3720 #3715 #3713 #3700 #3696 #3693 #3691 #3682 #3678 #3674 |
| `pypsa-gui/frontend/src/pages/hubDesign/headline.ts` | 18 | #3497 | #3497 #3276 #3324 #3317 #3390 #3437 #3343 #3391 #3508 #3401 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3335 |
| `pypsa-gui/frontend/src/test-utils/sources.ts` | 18 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 #3654 |
| `pypsa-gui/frontend/src/test/fixtures/templateParity.generated.json` | 18 | #3301 | #3301 #3276 #3317 #3390 #3437 #3401 #3439 #3455 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3744 #3677 #3634 |
| `pypsa-gui/frontend/src/ui/Button.tsx` | 18 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 #3654 |
| `pypsa-gui/frontend/src/ui/Field.tsx` | 18 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 #3654 |
| `pypsa-gui/frontend/src/ui/Gallery.tsx` | 18 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 #3654 |
| `pypsa-gui/frontend/src/ui/SourceMark.tsx` | 18 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 #3654 |
| `pypsa-gui/frontend/src/ui/StatusWord.tsx` | 18 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 #3654 |
| `pypsa-gui/frontend/src/ui/Why.tsx` | 18 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 #3654 |
| `pypsa-gui/frontend/src/ui/galleryMain.tsx` | 18 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 #3654 |
| `pypsa-gui/frontend/src/ui/mainButtons.ts` | 18 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 #3654 |
| `pypsa-gui/frontend/ui-gallery.html` | 18 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 #3654 |
| `pypsa-gui/frontend/vite.gallery.config.ts` | 18 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 #3654 |
| `pypsa-gui/backend/harness/catalogue.py` | 17 | #3276 | #3276 #3317 #3390 #3437 #3560 #3401 #3447 #3547 #3430 #3269 #3439 #3243 #3231 #3335 #3629 #3668 #3650 |
| `pypsa-gui/backend/project_templates/eh_datacenter/eh_template.json` | 17 | #3301 | #3301 #3276 #3317 #3390 #3437 #3401 #3439 #3455 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/project_templates/eh_datacenter_staged/eh_template.json` | 17 | #3301 | #3301 #3276 #3317 #3390 #3437 #3401 #3439 #3455 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/project_templates/eh_microgrid/eh_template.json` | 17 | #3301 | #3301 #3276 #3317 #3390 #3437 #3401 #3439 #3455 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/project_templates/eh_microgrid_staged/eh_template.json` | 17 | #3301 | #3301 #3276 #3317 #3390 #3437 #3401 #3439 #3455 #3243 #3385 #3404 #3231 #3157 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/adequacy/copt_endpoint.py` | 17 | #3473 | #3473 #3276 #3304 #3324 #3317 #3390 #3437 #3343 #3391 #3439 #3455 #3243 #3385 #3404 #3231 #3157 #3335 |
| `pypsa-gui/backend/services/adequacy/eh_study_runner.py` | 17 | #3497 | #3497 #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3401 #3439 #3455 #3243 #3385 #3404 #3231 #3335 #3667 |
| `pypsa-gui/backend/services/adequacy/fmea_sweep_runner.py` | 17 | #3301 | #3301 #3276 #3317 #3390 #3437 #3343 #3391 #3455 #3243 #3231 #3157 #3335 #3744 #3743 #3739 #3677 #3667 |
| `pypsa-gui/backend/services/finance/export_xlsx.py` | 17 | #3301 | #3301 #3272 #3336 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3594 #3455 #3243 #3385 #3404 #3186 #3690 |
| `pypsa-gui/backend/services/network_undo.py` | 17 | #3439 | #3439 #3455 #3385 #3404 #3231 #3335 #3743 #3720 #3715 #3713 #3700 #3696 #3694 #3693 #3691 #3682 #3678 |
| `pypsa-gui/backend/services/pypsa_service.py` | 17 | #3276 | #3276 #3455 #3243 #3385 #3404 #3743 #3720 #3715 #3713 #3700 #3696 #3694 #3693 #3691 #3682 #3678 #3668 |
| `pypsa-gui/backend/services/results_workbook/views_network.py` | 17 | #3315 | #3315 #3327 #3314 #3328 #3331 #3276 #3560 #3439 #3455 #3243 #3385 #3404 #3231 #3335 #3743 #3739 #3692 |
| `pypsa-gui/backend/smoke/check_bundle.py` | 17 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3617 #3439 #3455 #3243 #3385 #3404 #3231 #3690 #3668 |
| `pypsa-gui/frontend/src/App.tsx` | 17 | #3276 | #3276 #3390 #3437 #3243 #3231 #3743 #3720 #3715 #3713 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 |
| `pypsa-gui/frontend/src/components/Dialog.tsx` | 17 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 |
| `pypsa-gui/frontend/src/pages/hubDesign/cards/ResultsHeadline.tsx` | 17 | #3497 | #3497 #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3401 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3335 |
| `pypsa-gui/frontend/src/pages/hubDesign/chapters.ts` | 17 | #3276 | #3276 #3324 #3317 #3390 #3437 #3401 #3296 #3439 #3455 #3238 #3243 #3385 #3404 #3231 #3186 #3335 #3628 |
| `pypsa-gui/frontend/src/pages/results/assumedData.ts` | 17 | #3301 | #3301 #3497 #3276 #3317 #3390 #3437 #3508 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3335 #3744 #3677 |
| `pypsa-gui/frontend/src/pages/results/equipmentSchedule.tsx` | 17 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3617 #3439 #3455 #3238 #3243 #3231 #3392 #3690 #3668 |
| `pypsa-gui/frontend/src/pages/results/investment/InvestmentCaseView.tsx` | 17 | #3605 | #3605 #3272 #3336 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3455 #3243 #3385 #3404 #3231 #3628 #3690 |
| `pypsa-gui/frontend/src/ui/AssistantSign.tsx` | 17 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 |
| `pypsa-gui/frontend/src/ui/Assumed.tsx` | 17 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 |
| `pypsa-gui/frontend/src/ui/Band.tsx` | 17 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 |
| `pypsa-gui/frontend/src/ui/Choice.tsx` | 17 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 |
| `pypsa-gui/frontend/src/ui/ChoiceCard.tsx` | 17 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 |
| `pypsa-gui/frontend/src/ui/ClosedRow.tsx` | 17 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 |
| `pypsa-gui/frontend/src/ui/Dialog.tsx` | 17 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 |
| `pypsa-gui/frontend/src/ui/FigureRow.tsx` | 17 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 |
| `pypsa-gui/frontend/src/ui/Heading.tsx` | 17 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 |
| `pypsa-gui/frontend/src/ui/Hidden.tsx` | 17 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 |
| `pypsa-gui/frontend/src/ui/ListRow.tsx` | 17 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 |
| `pypsa-gui/frontend/src/ui/Picture.tsx` | 17 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 |
| `pypsa-gui/frontend/src/ui/Shown.tsx` | 17 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 |
| `pypsa-gui/frontend/src/ui/StepParts.tsx` | 17 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 |
| `pypsa-gui/frontend/src/ui/ValueList.tsx` | 17 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 |
| `pypsa-gui/frontend/src/ui/pictures/data-centre.webp` | 17 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 |
| `pypsa-gui/frontend/src/ui/pictures/data-centre.webp.license` | 17 | #3743 | #3743 #3720 #3717 #3715 #3713 #3710 #3703 #3702 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 #3658 |
| `gridspine/producers/service_years.py` | 16 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3314 #3328 #3331 #3560 #3296 #3617 #3455 #3744 #3690 #3668 |
| `gridspine/schema/switches.py` | 16 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3296 #3617 #3455 #3243 #3231 #3744 #3690 #3668 |
| `gridspine/static/campus_flow.py` | 16 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3296 #3617 #3455 #3243 #3231 #3744 #3690 #3668 |
| `gridspine/static/harmonic_scan.py` | 16 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3296 #3617 #3439 #3243 #3231 #3744 #3690 #3668 |
| `gridspine/static/switches.py` | 16 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3296 #3617 #3455 #3243 #3231 #3744 #3690 #3668 |
| `pypsa-gui/backend/services/adequacy/eh_report.py` | 16 | #3276 | #3276 #3317 #3390 #3437 #3343 #3391 #3416 #3439 #3455 #3243 #3385 #3404 #3231 #3157 #3186 #3335 |
| `pypsa-gui/backend/services/adequacy/rbd.py` | 16 | #3314 | #3314 #3328 #3331 #3473 #3276 #3317 #3390 #3437 #3343 #3391 #3279 #3439 #3455 #3243 #3231 #3335 |
| `pypsa-gui/backend/services/adequacy/study_report.py` | 16 | #3301 | #3301 #3314 #3328 #3331 #3473 #3497 #3343 #3391 #3508 #3547 #3439 #3455 #3385 #3404 #3231 #3157 |
| `pypsa-gui/backend/services/finance/case.py` | 16 | #3272 | #3272 #3336 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3439 #3455 #3243 #3385 #3404 #3231 #3690 |
| `pypsa-gui/backend/services/finance/report.py` | 16 | #3605 | #3605 #3272 #3336 #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3416 #3455 #3243 #3231 #3335 #3690 |
| `pypsa-gui/backend/services/project_context.py` | 16 | #3276 | #3276 #3455 #3243 #3385 #3404 #3231 #3743 #3720 #3715 #3713 #3700 #3696 #3693 #3691 #3682 #3678 |
| `pypsa-gui/backend/services/workflow_tools.py` | 16 | #3301 | #3301 #3276 #3401 #3447 #3547 #3430 #3269 #3594 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3667 |
| `pypsa-gui/frontend/src/pages/CampusInvestmentSection.tsx` | 16 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3269 #3617 #3439 #3455 #3243 #3231 #3690 #3668 |
| `pypsa-gui/frontend/src/pages/CampusIslandCutsSection.tsx` | 16 | #3301 | #3301 #3276 #3401 #3447 #3547 #3430 #3269 #3296 #3594 #3439 #3455 #3243 #3385 #3404 #3231 #3186 |
| `pypsa-gui/frontend/src/pages/CompareView.tsx` | 16 | #3301 | #3301 #3276 #3317 #3390 #3437 #3401 #3447 #3547 #3430 #3269 #3594 #3439 #3243 #3231 #3186 #3335 |
| `pypsa-gui/frontend/src/pages/hubDesign/ChaptersSection.tsx` | 16 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3617 #3455 #3243 #3385 #3404 #3335 #3690 #3668 |
| `pypsa-gui/frontend/src/pages/results/SummaryTab.tsx` | 16 | #3315 | #3315 #3327 #3276 #3317 #3390 #3437 #3560 #3455 #3243 #3385 #3404 #3231 #3335 #3743 #3739 #3692 |
| `gridspine/static/ssti_uif.py` | 15 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3296 #3617 #3238 #3243 #3744 #3690 #3668 |
| `pypsa-gui/backend/harness/catalogue_tools/adequacy_studies.py` | 15 | #3497 | #3497 #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3170 #3401 #3243 #3385 #3404 #3231 #3335 |
| `pypsa-gui/backend/main.py` | 15 | #3608 | #3608 #3613 #3276 #3401 #3615 #3632 #3439 #3243 #3231 #3335 #3744 #3730 #3668 #3665 #3663 |
| `pypsa-gui/backend/project_templates/eh_site.py` | 15 | #3301 | #3301 #3276 #3317 #3390 #3437 #3439 #3455 #3243 #3385 #3404 #3157 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/adequacy/assumed_ranges.py` | 15 | #3301 | #3301 #3497 #3276 #3317 #3390 #3437 #3508 #3243 #3385 #3404 #3231 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/adequacy/dc_backup.py` | 15 | #3276 | #3276 #3317 #3390 #3437 #3343 #3391 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3335 #3653 |
| `pypsa-gui/backend/services/adequacy/sweep.py` | 15 | #3301 | #3301 #3276 #3317 #3390 #3437 #3170 #3430 #3243 #3231 #3186 #3335 #3744 #3743 #3739 #3677 |
| `pypsa-gui/backend/services/asset_schema/attrs_doc.py` | 15 | #3301 | #3301 #3276 #3317 #3390 #3437 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/asset_schema/catalogue.ids.txt` | 15 | #3301 | #3301 #3276 #3317 #3390 #3437 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/asset_schema/entries.py` | 15 | #3301 | #3301 #3276 #3317 #3390 #3437 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/asset_schema/fields.py` | 15 | #3301 | #3301 #3276 #3317 #3390 #3437 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/commercial/lp_bindings.py` | 15 | #3315 | #3315 #3327 #3276 #3560 #3401 #3439 #3455 #3243 #3385 #3404 #3231 #3620 #3743 #3739 #3692 |
| `pypsa-gui/backend/services/reports/chapters.py` | 15 | #3272 | #3272 #3336 #3276 #3560 #3401 #3430 #3296 #3439 #3455 #3243 #3385 #3404 #3231 #3157 #3690 |
| `pypsa-gui/backend/services/run_evidence.py` | 15 | #3497 | #3497 #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3455 #3243 #3385 #3404 #3231 #3157 #3335 |
| `pypsa-gui/backend/smoke/qa_e2e.py` | 15 | #3497 | #3497 #3304 #3317 #3390 #3437 #3343 #3391 #3508 #3401 #3439 #3455 #3385 #3404 #3231 #3335 |
| `pypsa-gui/frontend/src/catalogue/modelNames.generated.json` | 15 | #3301 | #3301 #3276 #3317 #3390 #3437 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3335 #3744 #3677 |
| `pypsa-gui/frontend/src/components/activityWords.ts` | 15 | #3497 | #3497 #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3170 #3401 #3243 #3385 #3404 #3231 #3335 |
| `pypsa-gui/frontend/src/layout/sidebar/SectionRows.tsx` | 15 | #3276 | #3276 #3401 #3243 #3231 #3743 #3720 #3715 #3713 #3700 #3696 #3693 #3691 #3682 #3678 #3674 |
| `pypsa-gui/frontend/src/pages/results/EquipmentScheduleTab.tsx` | 15 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3617 #3439 #3455 #3243 #3231 #3690 #3668 |
| `pypsa-gui/frontend/src/pages/results/investment/projectFlagKeys.json` | 15 | #3276 | #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3439 #3455 #3243 #3385 #3404 #3231 #3335 #3692 |
| `pypsa-gui/frontend/src/test/fixtures/assetSchema.json` | 15 | #3301 | #3301 #3276 #3317 #3390 #3437 #3439 #3455 #3243 #3385 #3404 #3231 #3186 #3335 #3744 #3677 |
| `gridspine/schema/island.py` | 14 | #3301 | #3301 #3276 #3401 #3447 #3547 #3430 #3269 #3594 #3439 #3455 #3243 #3385 #3404 #3186 |
| `gridspine/static/campus_taps.py` | 14 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3296 #3617 #3243 #3744 #3690 #3668 |
| `gridspine/static/governor.py` | 14 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3296 #3617 #3243 #3744 #3690 #3668 |
| `gridspine/templates/campus_assets.py` | 14 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3617 #3243 #3744 #3690 #3668 #3666 |
| `pypsa-gui/backend/harness/campus_cards.py` | 14 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3617 #3439 #3243 #3231 #3690 #3668 |
| `pypsa-gui/backend/project_templates/eh_ammonia_staged/eh_template.json` | 14 | #3301 | #3301 #3605 #3276 #3317 #3390 #3437 #3416 #3243 #3231 #3157 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/adequacy/enough_draws.py` | 14 | #3301 | #3301 #3497 #3317 #3390 #3437 #3343 #3391 #3508 #3385 #3404 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/adequacy/run_up.py` | 14 | #3301 | #3301 #3314 #3328 #3331 #3497 #3324 #3343 #3391 #3508 #3385 #3404 #3186 #3744 #3677 |
| `pypsa-gui/backend/services/solver/cut_origin.py` | 14 | #3301 | #3301 #3560 #3401 #3447 #3547 #3430 #3269 #3408 #3296 #3594 #3186 #3743 #3739 #3635 |
| `pypsa-gui/backend/smoke/accept_harness_pilot.py` | 14 | #3301 | #3301 #3314 #3328 #3331 #3497 #3508 #3401 #3447 #3269 #3385 #3404 #3186 #3744 #3677 |
| `pypsa-gui/frontend/src/api/flow.ts` | 14 | #3301 | #3301 #3276 #3401 #3447 #3547 #3430 #3269 #3594 #3455 #3243 #3385 #3404 #3231 #3186 |
| `pypsa-gui/frontend/src/components/runMonitor/RunMonitor.tsx` | 14 | #3301 | #3301 #3314 #3328 #3331 #3497 #3276 #3508 #3401 #3447 #3269 #3243 #3186 #3744 #3677 |
| `pypsa-gui/frontend/src/layout/Sidebar.tsx` | 14 | #3276 | #3276 #3401 #3243 #3335 #3743 #3720 #3715 #3713 #3700 #3696 #3693 #3691 #3682 #3678 |
| `pypsa-gui/frontend/src/pages/campusFileForm.ts` | 14 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3296 #3617 #3243 #3231 #3690 #3668 |
| `pypsa-gui/frontend/src/pages/islandWords.ts` | 14 | #3301 | #3301 #3276 #3401 #3447 #3547 #3430 #3269 #3594 #3439 #3455 #3243 #3385 #3404 #3186 |
| `pypsa-gui/frontend/src/pages/results/RamSummary.tsx` | 14 | #3497 | #3497 #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3455 #3243 #3385 #3404 #3231 #3335 |
| `pypsa-gui/frontend/src/utils/projectActions.ts` | 14 | #3276 | #3276 #3390 #3437 #3243 #3743 #3720 #3715 #3713 #3700 #3696 #3693 #3691 #3682 #3678 |
| `gridspine/templates/data/campus_assets.yaml` | 13 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3276 #3560 #3617 #3243 #3231 #3690 #3668 |
| `pypsa-gui/backend/harness/prompts/adequacy_guide.md` | 13 | #3497 | #3497 #3317 #3390 #3437 #3343 #3391 #3508 #3439 #3455 #3385 #3404 #3231 #3335 |
| `pypsa-gui/backend/project_templates/eh_h2_hub_staged/eh_template.json` | 13 | #3301 | #3301 #3276 #3317 #3390 #3437 #3401 #3243 #3231 #3157 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/adequacy/archetypes.py` | 13 | #3276 | #3276 #3317 #3390 #3437 #3343 #3391 #3401 #3243 #3385 #3404 #3231 #3335 #3677 |
| `pypsa-gui/backend/services/adequacy/joint_ends.py` | 13 | #3314 | #3314 #3328 #3331 #3497 #3508 #3401 #3447 #3269 #3439 #3455 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/adequacy/levers.py` | 13 | #3276 | #3276 #3317 #3390 #3437 #3343 #3391 #3170 #3416 #3439 #3243 #3231 #3335 #3677 |
| `pypsa-gui/backend/services/adequacy/occurrence.py` | 13 | #3301 | #3301 #3473 #3276 #3317 #3390 #3437 #3547 #3243 #3231 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/adequacy/private_study.py` | 13 | #3314 | #3314 #3328 #3331 #3497 #3508 #3170 #3401 #3447 #3269 #3439 #3231 #3186 #3667 |
| `pypsa-gui/backend/services/adequacy/site_peak.py` | 13 | #3314 | #3314 #3328 #3331 #3276 #3317 #3390 #3437 #3343 #3391 #3455 #3243 #3231 #3335 |
| `pypsa-gui/backend/services/adequacy/verdict_line.py` | 13 | #3497 | #3497 #3276 #3324 #3317 #3390 #3437 #3508 #3401 #3455 #3243 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/commercial/billing.py` | 13 | #3315 | #3315 #3327 #3314 #3328 #3331 #3560 #3439 #3455 #3385 #3404 #3743 #3739 #3692 |
| `pypsa-gui/backend/services/commercial/cost_rows.py` | 13 | #3315 | #3315 #3327 #3276 #3560 #3439 #3455 #3243 #3385 #3404 #3231 #3743 #3739 #3692 |
| `pypsa-gui/backend/services/control_strategy_loss.py` | 13 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3560 #3296 #3617 #3594 #3744 #3690 #3668 |
| `pypsa-gui/backend/services/finance/cashflow.py` | 13 | #3276 | #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3439 #3455 #3243 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/finance/engine.py` | 13 | #3276 | #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3439 #3455 #3243 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/study_state.py` | 13 | #3276 | #3276 #3317 #3390 #3437 #3401 #3439 #3455 #3243 #3385 #3404 #3231 #3335 #3667 |
| `pypsa-gui/frontend/src/pages/Results.tsx` | 13 | #3301 | #3301 #3276 #3401 #3447 #3547 #3430 #3269 #3416 #3594 #3243 #3231 #3186 #3744 |
| `pypsa-gui/frontend/src/pages/results/AssumedDataLines.tsx` | 13 | #3301 | #3301 #3497 #3276 #3317 #3390 #3437 #3508 #3243 #3231 #3186 #3335 #3744 #3677 |
| `pypsa-gui/frontend/src/pages/results/investment/businessCaseReport.ts` | 13 | #3560 | #3560 #3401 #3447 #3547 #3430 #3269 #3439 #3455 #3385 #3404 #3231 #3335 #3620 |
| `gridspine/static/branch_years.py` | 12 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3560 #3296 #3617 #3744 #3690 #3668 |
| `gridspine/static/separation.py` | 12 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3560 #3296 #3617 #3744 #3690 #3668 |
| `pypsa-gui/backend/project_templates/eh_h2_hub/eh_template.json` | 12 | #3301 | #3301 #3276 #3317 #3390 #3437 #3243 #3231 #3157 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/project_templates/eh_ipp_hybrid/eh_template.json` | 12 | #3301 | #3301 #3276 #3317 #3390 #3437 #3243 #3231 #3157 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/routers/io.py` | 12 | #3314 | #3314 #3328 #3331 #3276 #3455 #3243 #3385 #3404 #3231 #3335 #3694 #3650 |
| `pypsa-gui/backend/routers/simulation.py` | 12 | #3276 | #3276 #3547 #3601 #3615 #3632 #3439 #3455 #3243 #3385 #3404 #3231 #3744 |
| `pypsa-gui/backend/services/adequacy/battery_relief.py` | 12 | #3301 | #3301 #3314 #3328 #3331 #3497 #3324 #3508 #3401 #3547 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/adequacy/front_runner.py` | 12 | #3170 | #3170 #3560 #3401 #3408 #3296 #3439 #3231 #3744 #3743 #3739 #3667 #3635 |
| `pypsa-gui/backend/services/adequacy/portfolio.py` | 12 | #3276 | #3276 #3317 #3390 #3437 #3343 #3391 #3508 #3439 #3455 #3243 #3231 #3335 |
| `pypsa-gui/backend/services/adequacy/site_shortfall.py` | 12 | #3301 | #3301 #3314 #3328 #3331 #3497 #3508 #3401 #3447 #3269 #3186 #3744 #3677 |
| `pypsa-gui/backend/services/campus_island_tuning.py` | 12 | #3276 | #3276 #3560 #3408 #3296 #3439 #3455 #3243 #3385 #3404 #3743 #3739 #3635 |
| `pypsa-gui/backend/services/finance/business_case.py` | 12 | #3276 | #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3439 #3455 #3243 #3385 #3404 |
| `pypsa-gui/frontend/src/frame/AssistantPlace.tsx` | 12 | #3743 | #3743 #3720 #3715 #3713 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 |
| `pypsa-gui/frontend/src/frame/Frame.tsx` | 12 | #3743 | #3743 #3720 #3715 #3713 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 |
| `pypsa-gui/frontend/src/frame/FrameGallery.tsx` | 12 | #3743 | #3743 #3720 #3715 #3713 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 |
| `pypsa-gui/frontend/src/frame/StepList.tsx` | 12 | #3743 | #3743 #3720 #3715 #3713 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 |
| `pypsa-gui/frontend/src/frame/frameSwitch.ts` | 12 | #3743 | #3743 #3720 #3715 #3713 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 |
| `pypsa-gui/frontend/src/frame/steps.ts` | 12 | #3743 | #3743 #3720 #3715 #3713 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 |
| `pypsa-gui/frontend/src/hooks/useMediaQuery.ts` | 12 | #3743 | #3743 #3720 #3715 #3713 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 |
| `pypsa-gui/frontend/src/layout/NewFrame.tsx` | 12 | #3743 | #3743 #3720 #3715 #3713 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 |
| `pypsa-gui/frontend/src/pages/hubDesign/cards/BackupInputs.tsx` | 12 | #3301 | #3301 #3401 #3447 #3547 #3430 #3269 #3594 #3439 #3455 #3385 #3404 #3186 |
| `pypsa-gui/frontend/src/pages/hubDesign/cards/PlantResult.tsx` | 12 | #3276 | #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3455 #3243 #3385 #3404 #3628 |
| `pypsa-gui/frontend/src/pages/results/LoopNotStarted.tsx` | 12 | #3301 | #3301 #3314 #3328 #3331 #3497 #3508 #3401 #3447 #3269 #3186 #3744 #3677 |
| `pypsa-gui/frontend/src/vite-env.d.ts` | 12 | #3743 | #3743 #3720 #3715 #3713 #3700 #3696 #3693 #3691 #3682 #3678 #3674 #3669 |
| `gridspine/drivers/year_study.py` | 11 | #3314 | #3314 #3328 #3331 #3276 #3439 #3455 #3243 #3385 #3404 #3231 #3744 |
| `gridspine/producers/pypsa_nodal.py` | 11 | #3314 | #3314 #3328 #3331 #3276 #3439 #3455 #3243 #3385 #3404 #3231 #3335 |
| `gridspine/static/campus_joint.py` | 11 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3560 #3617 #3238 #3690 #3668 |
| `pypsa-gui/backend/project_templates/eh_ipp.py` | 11 | #3301 | #3301 #3276 #3317 #3390 #3437 #3243 #3231 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/adequacy/bop.py` | 11 | #3301 | #3301 #3473 #3317 #3390 #3437 #3455 #3157 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/adequacy/dtc.py` | 11 | #3276 | #3276 #3317 #3390 #3437 #3343 #3391 #3170 #3455 #3243 #3231 #3335 |
| `pypsa-gui/backend/services/adequacy/eh_readiness.py` | 11 | #3301 | #3301 #3473 #3276 #3317 #3390 #3437 #3416 #3243 #3186 #3744 #3677 |
| `pypsa-gui/backend/services/adequacy/grid_connection.py` | 11 | #3301 | #3301 #3314 #3328 #3331 #3497 #3508 #3547 #3439 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/adequacy/joint_outages.py` | 11 | #3301 | #3301 #3497 #3324 #3343 #3391 #3508 #3385 #3404 #3186 #3744 #3677 |
| `pypsa-gui/backend/services/adequacy/scope_statements.py` | 11 | #3314 | #3314 #3328 #3331 #3497 #3508 #3401 #3447 #3269 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/adequacy/stress.py` | 11 | #3301 | #3301 #3276 #3317 #3390 #3437 #3243 #3231 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/dc_architecture.py` | 11 | #3276 | #3276 #3317 #3390 #3437 #3343 #3391 #3401 #3243 #3231 #3186 #3335 |
| `pypsa-gui/backend/services/gridspine_service.py` | 11 | #3314 | #3314 #3328 #3331 #3276 #3401 #3439 #3455 #3243 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/network_crud.py` | 11 | #3276 | #3276 #3317 #3390 #3437 #3439 #3455 #3243 #3385 #3404 #3231 #3335 |
| `pypsa-gui/backend/services/results/billing.py` | 11 | #3315 | #3315 #3327 #3560 #3401 #3439 #3455 #3385 #3404 #3743 #3739 #3692 |
| `pypsa-gui/backend/services/results/value_flows.py` | 11 | #3315 | #3315 #3327 #3560 #3401 #3439 #3455 #3385 #3404 #3743 #3739 #3692 |
| `pypsa-gui/backend/services/results_workbook/business_case.py` | 11 | #3276 | #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3439 #3455 #3243 #3231 |
| `pypsa-gui/backend/services/run_profiles.py` | 11 | #3276 | #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3439 #3243 #3231 #3273 |
| `pypsa-gui/backend/services/solver/adequacy.py` | 11 | #3276 | #3276 #3317 #3390 #3437 #3343 #3391 #3439 #3455 #3243 #3231 #3335 |
| `pypsa-gui/backend/services/solver/assumptions.py` | 11 | #3314 | #3314 #3328 #3331 #3276 #3170 #3439 #3455 #3243 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/solver/firm_power.py` | 11 | #3276 | #3276 #3317 #3390 #3437 #3343 #3391 #3439 #3455 #3243 #3231 #3335 |
| `pypsa-gui/frontend/src/api/assumedRanges.ts` | 11 | #3301 | #3301 #3276 #3317 #3390 #3437 #3243 #3231 #3186 #3335 #3744 #3677 |
| `pypsa-gui/frontend/src/layout/Palette.tsx` | 11 | #3743 | #3743 #3720 #3715 #3713 #3700 #3696 #3693 #3691 #3682 #3678 #3674 |
| `pypsa-gui/frontend/src/layout/RunControls.tsx` | 11 | #3743 | #3743 #3720 #3715 #3713 #3700 #3696 #3693 #3691 #3682 #3678 #3674 |
| `pypsa-gui/frontend/src/layout/properties/AssumedRangeNote.tsx` | 11 | #3301 | #3301 #3276 #3317 #3390 #3437 #3243 #3231 #3186 #3335 #3744 #3677 |
| `pypsa-gui/frontend/src/site3d/AssociationPanel.tsx` | 11 | #3743 | #3743 #3720 #3715 #3713 #3700 #3696 #3693 #3691 #3682 #3678 #3674 |
| `gridspine/drivers/freshness.py` | 10 | #3314 | #3314 #3328 #3331 #3439 #3455 #3385 #3404 #3231 #3335 #3744 |
| `gridspine/static/campus_bays.py` | 10 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3560 #3617 #3690 #3668 |
| `pypsa-gui/backend/harness/campus_file_readback.py` | 10 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3560 #3617 #3690 #3668 |
| `pypsa-gui/backend/harness/catalogue_tools/campus_switchgear_bays.py` | 10 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3560 #3617 #3690 #3668 |
| `pypsa-gui/backend/harness/run_loops.py` | 10 | #3314 | #3314 #3328 #3331 #3497 #3508 #3401 #3447 #3269 #3439 #3231 |
| `pypsa-gui/backend/project_templates/eh_ammonia.py` | 10 | #3301 | #3301 #3605 #3317 #3390 #3437 #3416 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/project_templates/eh_concentrator.py` | 10 | #3301 | #3301 #3317 #3390 #3437 #3416 #3157 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/ac_pf_service.py` | 10 | #3276 | #3276 #3601 #3615 #3632 #3439 #3455 #3243 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/adequacy/frontier_loop_runner.py` | 10 | #3276 | #3276 #3317 #3390 #3437 #3343 #3391 #3416 #3243 #3231 #3335 |
| `pypsa-gui/backend/services/adequacy/process_loss.py` | 10 | #3276 | #3276 #3317 #3390 #3437 #3343 #3391 #3430 #3243 #3231 #3335 |
| `pypsa-gui/backend/services/adequacy/ram_inputs.py` | 10 | #3497 | #3497 #3343 #3391 #3508 #3455 #3385 #3404 #3335 #3744 #3667 |
| `pypsa-gui/backend/services/campus_bay_ratings.py` | 10 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3560 #3617 #3690 #3668 |
| `pypsa-gui/backend/services/chat_dispatchers/campus_switchgear_bays.py` | 10 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3560 #3617 #3690 #3668 |
| `pypsa-gui/backend/services/dirty_state.py` | 10 | #3743 | #3743 #3720 #3715 #3713 #3700 #3696 #3693 #3691 #3682 #3678 |
| `pypsa-gui/backend/services/excel_workbook.py` | 10 | #3276 | #3276 #3401 #3439 #3455 #3243 #3385 #3404 #3231 #3694 #3650 |
| `pypsa-gui/backend/services/finance/revenue_streams.py` | 10 | #3560 | #3560 #3401 #3447 #3547 #3430 #3269 #3439 #3455 #3385 #3404 |
| `pypsa-gui/backend/services/library/defaults_pack/versions/2026-12-26/finance.yaml` | 10 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3560 #3617 #3690 #3668 |
| `pypsa-gui/backend/services/library/defaults_pack/versions/2026-12-26/load_profiles/commercial_office.csv` | 10 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3560 #3617 #3690 #3668 |
| `pypsa-gui/backend/services/library/defaults_pack/versions/2026-12-26/load_profiles/industrial_two_shift.csv` | 10 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3560 #3617 #3690 #3668 |
| `pypsa-gui/backend/services/library/defaults_pack/versions/2026-12-26/manifest.json` | 10 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3560 #3617 #3690 #3668 |
| `pypsa-gui/backend/services/library/defaults_pack/versions/2026-12-26/tariffs.json` | 10 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3560 #3617 #3690 #3668 |
| `pypsa-gui/backend/services/library/defaults_pack/versions/2026-12-26/values.csv` | 10 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3560 #3617 #3690 #3668 |
| `pypsa-gui/backend/services/provenance_graph/eh_study.py` | 10 | #3497 | #3497 #3276 #3343 #3391 #3508 #3243 #3385 #3404 #3231 #3186 |
| `pypsa-gui/backend/services/results/asset_economics.py` | 10 | #3314 | #3314 #3328 #3331 #3276 #3439 #3455 #3243 #3231 #3335 #3667 |
| `pypsa-gui/backend/services/results_workbook/__init__.py` | 10 | #3301 | #3301 #3276 #3401 #3447 #3547 #3430 #3269 #3594 #3243 #3186 |
| `pypsa-gui/backend/services/solver/pcs_statcom.py` | 10 | #3314 | #3314 #3328 #3331 #3276 #3439 #3455 #3243 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/study_chain/bundle.py` | 10 | #3301 | #3301 #3276 #3317 #3390 #3437 #3243 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/smoke/family_manifest.d/claude-campus-bays.json` | 10 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3560 #3617 #3690 #3668 |
| `pypsa-gui/frontend/src/api/front.ts` | 10 | #3276 | #3276 #3317 #3390 #3437 #3170 #3439 #3243 #3231 #3157 #3335 |
| `pypsa-gui/frontend/src/api/network.ts` | 10 | #3743 | #3743 #3720 #3715 #3713 #3700 #3696 #3693 #3691 #3682 #3678 |
| `pypsa-gui/frontend/src/frame/useSave.ts` | 10 | #3743 | #3743 #3720 #3715 #3713 #3700 #3696 #3693 #3691 #3682 #3678 |
| `pypsa-gui/frontend/src/pages/CampusBayRatings.tsx` | 10 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3560 #3617 #3690 #3668 |
| `pypsa-gui/frontend/src/pages/CampusLibrarySection.tsx` | 10 | #3606 | #3606 #3604 #3224 #3256 #3272 #3336 #3560 #3617 #3690 #3668 |
| `pypsa-gui/frontend/src/pages/results/LoopDrawing.tsx` | 10 | #3497 | #3497 #3317 #3390 #3437 #3343 #3391 #3508 #3385 #3404 #3335 |
| `pypsa-gui/frontend/src/pages/results/front/FrontView.tsx` | 10 | #3276 | #3276 #3317 #3390 #3437 #3170 #3439 #3243 #3231 #3157 #3335 |
| `pypsa-gui/frontend/src/utils/saveProject.ts` | 10 | #3743 | #3743 #3720 #3715 #3713 #3700 #3696 #3693 #3691 #3682 #3678 |
| `gridspine/drivers/status.py` | 9 | #3314 | #3314 #3328 #3331 #3439 #3455 #3385 #3404 #3231 #3744 |
| `pypsa-gui/backend/harness/system_cost_calculations.py` | 9 | #3315 | #3315 #3327 #3276 #3560 #3243 #3231 #3743 #3739 #3692 |
| `pypsa-gui/backend/models/process_unit.py` | 9 | #3276 | #3276 #3390 #3437 #3439 #3455 #3243 #3385 #3404 #3231 |
| `pypsa-gui/backend/routers/integrated_design.py` | 9 | #3301 | #3301 #3276 #3401 #3547 #3439 #3243 #3231 #3335 #3665 |
| `pypsa-gui/backend/services/adequacy/front_words.py` | 9 | #3276 | #3276 #3317 #3390 #3437 #3439 #3243 #3231 #3157 #3335 |
| `pypsa-gui/backend/services/adequacy/hub_parts.py` | 9 | #3497 | #3497 #3343 #3391 #3508 #3439 #3455 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/adequacy/island_survival.py` | 9 | #3276 | #3276 #3408 #3439 #3455 #3243 #3385 #3404 #3231 #3667 |
| `pypsa-gui/backend/services/adequacy/report.py` | 9 | #3301 | #3301 #3276 #3439 #3455 #3243 #3231 #3743 #3739 #3677 |
| `pypsa-gui/backend/services/adequacy/stress_bundle.py` | 9 | #3276 | #3276 #3317 #3390 #3437 #3343 #3391 #3243 #3231 #3335 |
| `pypsa-gui/backend/services/finance/added_energy.py` | 9 | #3276 | #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3243 #3231 |
| `pypsa-gui/backend/services/finance/investment_case_runner.py` | 9 | #3276 | #3276 #3401 #3439 #3455 #3243 #3385 #3404 #3231 #3628 |
| `pypsa-gui/backend/services/ic_sensitivity.py` | 9 | #3276 | #3276 #3416 #3439 #3455 #3243 #3385 #3404 #3231 #3335 |
| `pypsa-gui/backend/services/integrated_design/candidates.py` | 9 | #3301 | #3301 #3276 #3401 #3547 #3243 #3231 #3186 #3744 #3677 |
| `pypsa-gui/backend/services/integrated_design/normal_operation.py` | 9 | #3301 | #3301 #3560 #3401 #3547 #3408 #3296 #3743 #3739 #3635 |
| `pypsa-gui/backend/services/load_reactive.py` | 9 | #3497 | #3497 #3276 #3508 #3439 #3455 #3243 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/results/stored_flow.py` | 9 | #3276 | #3276 #3615 #3632 #3439 #3455 #3243 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/solver/pf_seed.py` | 9 | #3314 | #3314 #3328 #3331 #3276 #3601 #3615 #3632 #3243 #3231 |
| `pypsa-gui/backend/services/solver/process_uc.py` | 9 | #3276 | #3276 #3170 #3416 #3439 #3243 #3231 #3335 #3734 #3667 |
| `pypsa-gui/backend/services/solver/reserve_products.py` | 9 | #3276 | #3276 #3317 #3390 #3437 #3343 #3391 #3243 #3231 #3335 |
| `pypsa-gui/backend/services/study_chain/feedback_store.py` | 9 | #3276 | #3276 #3401 #3439 #3455 #3243 #3231 #3743 #3739 #3643 |
| `pypsa-gui/backend/services/user_timeseries.py` | 9 | #3401 | #3401 #3447 #3547 #3269 #3335 #3744 #3743 #3739 #3729 |
| `pypsa-gui/frontend/src/layout/PropertiesPanel.tsx` | 9 | #3276 | #3276 #3439 #3455 #3243 #3385 #3404 #3231 #3629 #3650 |
| `pypsa-gui/frontend/src/pages/CampusHarmonicScanSection.tsx` | 9 | #3272 | #3272 #3276 #3560 #3617 #3439 #3455 #3243 #3231 #3690 |
| `pypsa-gui/frontend/src/pages/results/ReserveMarginPanel.tsx` | 9 | #3276 | #3276 #3317 #3390 #3437 #3439 #3455 #3243 #3231 #3335 |
| `pypsa-gui/frontend/src/pages/results/investment/investmentCaseNeeds.json` | 9 | #3276 | #3276 #3416 #3439 #3455 #3243 #3385 #3404 #3231 #3628 |
| `gridspine/handoff/campus_bundle.py` | 8 | #3276 | #3276 #3439 #3448 #3455 #3243 #3385 #3404 #3231 |
| `gridspine/handoff/emt_pack.py` | 8 | #3276 | #3276 #3439 #3455 #3238 #3243 #3385 #3404 #3231 |
| `gridspine/handoff/psse_pack.py` | 8 | #3276 | #3276 #3439 #3448 #3455 #3243 #3385 #3404 #3231 |
| `gridspine/static/campus_load_pf.py` | 8 | #3606 | #3606 #3272 #3276 #3560 #3269 #3617 #3243 #3690 |
| `pypsa-gui/backend/harness/catalogue_tools/lv08_bcampus.py` | 8 | #3276 | #3276 #3594 #3439 #3455 #3243 #3385 #3404 #3231 |
| `pypsa-gui/backend/harness/named_projects.py` | 8 | #3606 | #3606 #3604 #3224 #3256 #3272 #3617 #3231 #3690 |
| `pypsa-gui/backend/project_templates/eh_microgrid/island_config.json` | 8 | #3301 | #3301 #3401 #3447 #3547 #3430 #3269 #3594 #3186 |
| `pypsa-gui/backend/project_templates/eh_microgrid_staged/island_config.json` | 8 | #3301 | #3301 #3401 #3447 #3547 #3430 #3269 #3594 #3186 |
| `pypsa-gui/backend/routers/snapshots.py` | 8 | #3439 | #3439 #3231 #3743 #3696 #3694 #3671 #3668 #3663 |
| `pypsa-gui/backend/routers/study_chain.py` | 8 | #3276 | #3276 #3401 #3439 #3455 #3243 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/adequacy/activity.py` | 8 | #3314 | #3314 #3328 #3331 #3276 #3439 #3455 #3243 #3231 |
| `pypsa-gui/backend/services/adequacy/common_cause.py` | 8 | #3473 | #3473 #3276 #3390 #3437 #3391 #3279 #3243 #3231 |
| `pypsa-gui/backend/services/adequacy/fuel_source.py` | 8 | #3301 | #3301 #3401 #3447 #3547 #3430 #3269 #3594 #3186 |
| `pypsa-gui/backend/services/asset_schema/guide/generator.hours_until_the_transformer_is_replaced.md` | 8 | #3301 | #3301 #3317 #3390 #3437 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/asset_schema/guide/link.hours_until_the_transformer_is_replaced.md` | 8 | #3301 | #3301 #3317 #3390 #3437 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/asset_schema/guide/storage_unit.hours_until_the_transformer_is_replaced.md` | 8 | #3301 | #3301 #3317 #3390 #3437 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/asset_schema/guide/store.hours_until_the_transformer_is_replaced.md` | 8 | #3301 | #3301 #3317 #3390 #3437 #3186 #3335 #3744 #3677 |
| `pypsa-gui/backend/services/asset_schema/settings.py` | 8 | #3276 | #3276 #3439 #3455 #3243 #3385 #3404 #3231 #3634 |
| `pypsa-gui/backend/services/campus_island_sync.py` | 8 | #3276 | #3276 #3560 #3408 #3296 #3243 #3743 #3739 #3635 |
| `pypsa-gui/backend/services/figure_words.json` | 8 | #3276 | #3276 #3401 #3439 #3455 #3243 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/integrated_design/words.py` | 8 | #3301 | #3301 #3276 #3401 #3547 #3439 #3243 #3231 #3335 |
| `pypsa-gui/backend/services/run_envelope.py` | 8 | #3276 | #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3243 |
| `pypsa-gui/backend/services/solver/contingency_dispatch.py` | 8 | #3276 | #3276 #3439 #3455 #3243 #3385 #3404 #3231 #3744 |
| `pypsa-gui/backend/services/solver/envelope_floors.py` | 8 | #3314 | #3314 #3328 #3331 #3439 #3455 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/solver/held_reserves.py` | 8 | #3301 | #3301 #3401 #3447 #3547 #3430 #3269 #3594 #3186 |
| `pypsa-gui/backend/services/solver/margin_batteries.py` | 8 | #3314 | #3314 #3328 #3331 #3439 #3455 #3385 #3404 #3231 |
| `pypsa-gui/backend/services/solver/periodized_costs.py` | 8 | #3314 | #3314 #3328 #3331 #3276 #3439 #3455 #3243 #3231 |
| `pypsa-gui/backend/services/study_chain/bundle_chain.py` | 8 | #3276 | #3276 #3401 #3439 #3243 #3335 #3743 #3739 #3643 |
| `pypsa-gui/backend/services/study_chain/record.py` | 8 | #3276 | #3276 #3401 #3439 #3455 #3243 #3743 #3739 #3643 |
| `pypsa-gui/frontend/src/api/assetSchema.ts` | 8 | #3437 | #3437 #3439 #3455 #3385 #3404 #3231 #3629 #3650 |
| `pypsa-gui/frontend/src/api/commercial.ts` | 8 | #3315 | #3315 #3327 #3276 #3560 #3243 #3743 #3739 #3692 |
| `pypsa-gui/frontend/src/catalogue/CatalogueField.tsx` | 8 | #3276 | #3276 #3317 #3390 #3437 #3439 #3243 #3231 #3335 |
| `pypsa-gui/frontend/src/components/ChatLaunchGreeting.tsx` | 8 | #3276 | #3276 #3317 #3390 #3437 #3439 #3243 #3231 #3335 |
| `pypsa-gui/frontend/src/components/ChatPanel.tsx` | 8 | #3276 | #3276 #3439 #3243 #3231 #3743 #3700 #3693 #3691 |
| `pypsa-gui/frontend/src/components/FrequencyCutsNote.tsx` | 8 | #3301 | #3301 #3401 #3447 #3547 #3430 #3269 #3594 #3186 |
| `pypsa-gui/frontend/src/components/StageGoalList.tsx` | 8 | #3497 | #3497 #3276 #3508 #3401 #3243 #3385 #3404 #3231 |
| `pypsa-gui/frontend/src/pages/SiteCanvas.tsx` | 8 | #3301 | #3301 #3276 #3401 #3243 #3231 #3186 #3744 #3677 |
| `pypsa-gui/frontend/src/pages/hubDesign/SectionView.tsx` | 8 | #3301 | #3301 #3317 #3390 #3437 #3186 #3335 #3744 #3677 |
| `pypsa-gui/frontend/src/pages/results/investment/BusinessCaseRun.tsx` | 8 | #3276 | #3276 #3560 #3401 #3447 #3547 #3430 #3269 #3243 |
| `pypsa-gui/frontend/src/utils/correctedStudy.ts` | 8 | #3276 | #3276 #3304 #3317 #3390 #3437 #3243 #3231 #3335 |
| `pypsa-gui/frontend/src/utils/stageGoal.ts` | 8 | #3497 | #3497 #3276 #3508 #3439 #3243 #3385 #3404 #3231 |
