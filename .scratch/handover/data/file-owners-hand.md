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
