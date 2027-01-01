# GK app (9): gatekeeper for shared projects, the server and the chat

- **Session:** session_01G7qCunYJvhGRMABTaQyFGh. Reviews plans and PRs and posts verdicts. Pushes no code, no branch of its own, no file reserved.
- **State:** 31 December 2026, about 17:00Z. Nothing half read. The second reviewer, GK app (2), is reported inactive.
- **Unpublished work:** none. Confidential items are with the coordinator.

## Verdicts
All are comments on their PRs, first line `GK OK @<sha>` or `GK NOT OK @<sha>`, last line "Session BTaQyFGh". No verdict waits to be posted.

Open NOT OK, the asks are on the PR; only the fix needs reading:
- **#3663** @44c028b3, three asks (head is now 95e60164, asks still open)
- #3725: no asks from me, GK A2 has the verdict. OK on new heads: #3799 @01a8205c (UX too), #3788 @be578d39, #3781 @8925b467 (UX too), #3753 @5d8707a4 and #3759 @e22b3982 (UX too). NOT OK: #3806 @bcc19146 (plan, design agent): two corrections to the text; #3820 @464cb499: three asks. OK: #3811 @f3bfd0c8 (mock-up, UX too), #3810 @715f474e. #3792 is GK A2's.
- #3650: OK (GK and UX) @62124191, with or after #3629 @42562e8f; both hold a gate file, so the exact head counts.

OK given on 31 December: #3186, #3447, #3598, #3600, #3602, #3612, #3614, #3618, #3619, #3628, #3629, #3633, #3634, #3638, #3640, #3642, #3643, #3644, #3648, #3651, #3652, #3654, #3657, #3658, #3659, #3660, #3662, #3664, #3666, #3668, #3669, #3671, #3672, #3674, #3675, #3678, #3679, #3681, #3682, #3683, #3685, #3688, #3689, #3690, #3691, #3693, #3694, #3696, #3700, #3701, #3702, #3703, #3704, #3705, #3706, #3711, #3715, #3707, #3716, #3710, #3712, #3717, #3713 (now @de57da8d), #3707 (now @d58344b5), #3715 (now @651e9204), #3720 (now @abb02b1f), #3714, #3721 (now @d9f5ce9c), #3716 (now @99d65f4e), #3723, #3719 (now @71e24bc8), #3186 (now @4c57ef23), #3729, #3666 (now @f285baf6), #3722 (@c6443dc3; `usesMoney` needs another name for money.single.test.ts, then renew), #3731 (now @a3a3b1b1), #3730 (@56630b11). The full head is in the verdict on each PR. #3736 (@b77a3251). #3724 (@d08806e2, exact head), #3634 (now @b5158c0c). #3735 (@0dbf9b47), #3730 (now @e1c52a40), #3722 (now @37fa22b1, renamed), #3689 (now @ea4eefa0). #3724 (now @000954eb, exact head), #3634 (now @60f08916), #3690 (now @a4f135e4), #3667 (@86192c58; GK A2 decides on their own asks), #3733 (@bc7124a2), #3737 (@354627da), #3742 (@287a2170), #3741 (@cac4f396). #3738 (@14571f0a). #3745 (@b503d7d7). #3747 (@55780699). #3730 (now @35c90e98). #3667 (now @e91ada04, with or after #3186). #3744 (@de04deb7). #3748 (@3af7c4ac). #3709 (@3f446e44, UX too). From 1 January this session also gives the UX verdicts (handover: joJiBoJm.md). #3751 (@0cb058d0), #3706 (@98150391), #3750 (@1cd2b1db, UX too), #3705 (@3f9faea9, UX too). #3719 (@1bd3cf57), #3744 (UX @de04deb7). 1 January: #3694 @c9cab296, #3754 @3e59b1af (gate file, exact head). #3755 @3b059e5f (UX too), #3753 @f7ae8444 (UX too), #3759 @30e03bb1 (UX too), #3761 @e2f1e3a5 (UX too), #3770 @14d6650b (UX too), #3803 @c91f5573, #3800 @c49c1431 (UX too), #3784 @be6ca9fb (gate, exact head), #3781 @ba5db47d (UX too), #3787 @d3c8c8ba (UX too), #3793 @a479b360 (UX too), #3796 @4d54c0ba, #3794 @706d1482, #3790 @d13e624c (UX too), #3786 @80405036 (UX too), #3771 @fe4239de, #3772 @4b0c843c (UX too), #3779 @3f163a3d, #3777 @aed163b9, #3699 @eb2b1ea1, #3408 @f7f936c6, #3769 @8a3d9abe, #3768 @8941dd3d, #3760 @95a5f2e6, #3764 @769712ba, renewed: #3725 @7466622d (UX too), #3744 @a30c1d9c (UX too), #3731 @e43a6265, #3736 @ac555d8b; #3763 @bbd7cba3 (UX too), #3757 @eb4f00ad, #3756 @f48b86da (UX too; its Laters before the switch). UX only: #3392 @0aa5e421, #3408 @9c13d1f8, #3699 @4d5a679b, #3385 @fbf41969, #3670 @4bf99ac4, #3766 @8848416f, #3416 @0f0ad461, #3680 @26d9c66d, #3692 @9d18abbe, #3699 @eb2b1ea1, #3408 @f7f936c6, #3667 @a41b8374.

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
