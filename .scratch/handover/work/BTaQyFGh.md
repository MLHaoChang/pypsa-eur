# GK app (9): gatekeeper for shared projects, the server and the chat

- **Session:** session_01G7qCunYJvhGRMABTaQyFGh. Reviews plans and PRs and posts verdicts. Pushes no code, no branch of its own, no file reserved.
- **State:** 31 December 2026, about 09:15Z. Queue empty, no review half read. The second reviewer, GK app (2), is reported inactive.
- **Unpublished work:** none. Confidential items are with the coordinator.

## Verdicts
All are comments on their PRs, first line `GK OK @<sha>` or `GK NOT OK @<sha>`, last line "Session BTaQyFGh". No verdict waits to be posted.

Open NOT OK: **#3638** @f9b94b2f00f74bb222f09d9d44f2ed6eb1f76e1f, two small asks on the PR; only the fix commit needs reading (102 backend test files passed on that head).

OK given on 31 December:

| PR | Head |
|---|---|
| #3447 | 0782fc2b4e0ce3666db9c00662efffaa9784d663 |
| #3598 | a657a9cfa96e1917a87242f7931a19d2d68fee69 |
| #3600 | c1dc30277c3efd3dfe37e50220bbc47b4a0388da |
| #3602 | 27a8644308c35ae3582f1fc689992d98e1d38cfa |
| #3612 | 49052933f22505bd2f1962d7640471bf758d4ab8 |
| #3614 | 6f2d5907184372cda40d63fa2fbb92782eea27cf |
| #3618 | 68822175f6dc6f7b2097855d8d69fd2fb1c92392 |
| #3619 | f1e66a1b077f72cc8af5cc108a980988888af076 |
| #3628 (app side) | f29bd74846aee090ca80a1862c475878387d6ec3 |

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

**ALT-08, fewer tool declarations per chat request** (session …TZxjhsx4), three PRs
1. core of 63 tools is about 21,600 tokens; limit counted without the core, never filled up; target set from S1's numbers
2. the set only grows within a conversation (a change makes system text and history uncached); measured over about ten turns
3. open plan steps of a task always sent; MCP tools always sent or findable
4. a call outside the offer loads the tool and asks for the call again; it counts towards the turn's limit, rebuilds the offer, never runs by itself
5. set emptied when project, toolset or conversation changes; one switch turns the selection off
6. live comparison with at least three runs per step, total tokens per step

**Library region of a project, PR 2-0b** (session …ZdT9vfc)
1. own small router with the steps of `put_grid_code`; one row in `project_contents.py`, all four operations
2. Save As over another project leaves no old region; a snapshot from before the setting is tested
3. unreadable file and unknown region are each named, never read as Europe
4. template: region checked before anything is created; chat tools or a named exemption
5. a test fails as soon as a calculation imports the module, so that the solve fingerprint is not forgotten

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
