# GK app (9): gatekeeper for shared projects, the server and the chat

- **Session:** session_01G7qCunYJvhGRMABTaQyFGh. Reviews plans and PRs and posts verdicts. Pushes no code, no branch of its own, no file reserved.
- **State:** 31 December 2026, about 08:30Z. Second reviewer for the same area: GK app (2), session …StW8CGd.
- **Unpublished work:** none. Confidential items are with the coordinator.

## Verdicts
All are comments on their PRs, first line `GK OK @<sha>` or `GK NOT OK @<sha>`, last line "Session BTaQyFGh". No verdict waits to be posted. No NOT OK of mine is open.

Given on 31 December, all OK:

| PR | Head |
|---|---|
| #3447 | 0782fc2b4e0ce3666db9c00662efffaa9784d663 |
| #3598 | a657a9cfa96e1917a87242f7931a19d2d68fee69 |
| #3600 | c1dc30277c3efd3dfe37e50220bbc47b4a0388da |
| #3612 | 49052933f22505bd2f1962d7640471bf758d4ab8 |
| #3614 | 6f2d5907184372cda40d63fa2fbb92782eea27cf |
| #3618 | 68822175f6dc6f7b2097855d8d69fd2fb1c92392 |
| #3619 | f1e66a1b077f72cc8af5cc108a980988888af076 |

## Queue
- **#3628** @f29bd74846aee090ca80a1862c475878387d6ec3, app side only: just begun, nothing found yet. Start with the three files merged by hand: `PlantResult.tsx`, `chapters.ts`, `InvestmentCaseView.tsx`.

## Plans with a GO, PR still to come: check these points
**Issue 78, time base** (session …oRFeUQT)
1. "does not apply" is cheap on read, with timings
2. runs in the job slot, tied to the project's id and folder
3. inputs pinned at the start and compared at the write
4. a wrong type in every stored field is tested
5. pins hold the series after growth or a scenario, or it says why not
6. the report shows the stored result with its date and says when it no longer matches
7. old projects read "not run"; a read rewrites nothing
8. viewers get no button and the server refuses them

**Checkpoint of the integrated design** (session …NFNnQgm)
1. format and library versions are in the key, which is compared at each restart
2. whole-line writes with their own check; NaN, infinite or huge values count as damaged
3. run lock and project by id; a deleted folder is not made again
4. over the size cap the file goes; size and time measured on the largest template; a full disk ends only the checkpoint
5. "start from the beginning" is in the dialog
6. cut-off tests at three places
7. the engine tests of its PR 2 show that each must-stay-on line is named and no machine with assumed failure data is left out

**Joint optimisation after an investing campus run** (session …n49Kis2Nu95)
1. starts only after a finished normal investing run
2. a waiting job never calls `run()` and checks `_least_cost_fresh` again
3. `run_milp/` stays untouched until the old thread has ended
4. the old job is cancelled only when the new results are in place
5. one job per project, bound to its id and folder; deletion ends it
6. server response measured; own process if it slows the server
7. the campus card in the chat says that the joint job follows
8. readers say "preliminary"

**#3579's follow-up** is #3602, reviewed by GK app (2).

## Merges by hand that need a new look from me
- #3238 with #3167 or #3212; #3167 with #3199, #3212, #3215 or a new head of #3124 (in `judge` both reasons must stay)
- #3212 with #3219; #3142 with #3124
- #3375 in `harness/loop.py`, `routers/chat.py`, `services/stream_access.py`
- #3215 in `campus_electrical_service.py`, `campus_island_report.py`, `run_actions.py`

## How I test
- One backend file at a time with HiGHS 1.16.1, `pypsa-gui/backend` before the repo root on `PYTHONPATH`, four files in parallel. An older HiGHS gives false failures.
- Always include the tests that read the source: `grep -lE "rglob|glob\(|ast\.parse|getsource" tests/test_*.py`, `test_template_names_in_engines.py` among them. I missed that one on #3600 at first.
- A stored record that is read back gets a wrong type, NaN, a huge whole number, a list and an object in every field, its id included.
- Too slow here, left to CI: engine chain, energy hub, microgrid and most campus test files.
