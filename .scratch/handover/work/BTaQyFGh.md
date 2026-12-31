# GK app (9): gatekeeper for shared projects, the server and the chat

- **Session:** session_01G7qCunYJvhGRMABTaQyFGh. Reviews plans and PRs and posts verdicts. Pushes no code, no branch of its own, no file reserved.
- **State:** 31 December 2026, about 17:00Z. Nothing half read. The second reviewer, GK app (2), is reported inactive.
- **Unpublished work:** none. Confidential items are with the coordinator.

## Verdicts
All are comments on their PRs, first line `GK OK @<sha>` or `GK NOT OK @<sha>`, last line "Session BTaQyFGh". No verdict waits to be posted.

Open NOT OK, the asks are on the PR; only the fix needs reading:
- **#3663** @44c028b3, three asks (head is now 95e60164, asks still open)
- **#3707** @113f06dd9ea9d8d740afb0be1d688da4cdaa29f1, six asks (Word files read with wrong figures); **#3709** @6a6924e250297e57a1a1f1ed50795cc9f0d27e0c, seven asks (chart frame: axes, limits, numbers); **#3710** @12d9feebbdd4954a39679c1e6418535b50087da5, two asks (data table: typed value lost, "1,200"); **#3712** @6f96674ad850350ae4dd78f3f5bf7b034e172071, two asks (values over years); **#3714** @1ce96d55b34bc1e7c9cb81d4232f06e02923d548, one ask (island strategy finding: wrong run kind); **#3713** @a736f41c386525c481759ac9eca58563a0b97aa3, one ask (show the year a price is expected for)
- **#3650** @645558b449e88164d16c996a2062e640f4c33d96 has the OK, but gets one more push (guard for the gridspine import); renew then

OK given on 31 December: #3186, #3447, #3598, #3600, #3602, #3612, #3614, #3618, #3619, #3628, #3629, #3633, #3634, #3638, #3640, #3642, #3643, #3644, #3648, #3651, #3652, #3654, #3657, #3658, #3659, #3660, #3662, #3664, #3666, #3668, #3669, #3671, #3672, #3674, #3675, #3678, #3679, #3681, #3682, #3683, #3685, #3688, #3689, #3690, #3691, #3693, #3694, #3696, #3700, #3701, #3702, #3703, #3704, #3705, #3706, #3711, #3715. The full head is in the verdict on each PR.

To check in later PRs:
- the page that follows #3685: it sends `read_roles`; somebody whose role became fixed meanwhile does not hide the 409
- the page that first uses #3689: about 20 cards at a time, ask again first for those not read; a stopped run is not called failed
- the page that first uses #3705: three points on the PR (`stepHours`, 29 February, errors caught)
- the queue that first uses #3672: helper processes of a run must be counted (CX-094)
- the parts that draw the props of #3702 and #3703 (points on both PRs): `error` and `outOfDate` drawn and tested; no sum over mixed units, with missing values or with a wrong `hours` length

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
