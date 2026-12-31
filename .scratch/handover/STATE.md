DRIVER: Claude

# State of the work

Only the owner changes the driver. The part between the two markers is written by `tools/handover.py`; everything below it is kept by hand and dated.

<!-- generated: begin -->

Read from GitHub on 31 December 2026, 07:52 UTC by `tools/handover.py`.

- **master:** `20b89ef806e219aab608e0b5f63d857996340b6e`
- **Open pull requests:** 73, and 17 old drafts
- **Batches open:** [#3624](https://github.com/MLHaoChang/pypsa-eur/pull/3624) Merge batch 87: reactive power limits, shared unit data, faster and steadier tests, and four more @16d6562bef
- **Last landings on master:**
  - 31 Dec 07:06Z [#3599](https://github.com/MLHaoChang/pypsa-eur/pull/3599) (20b89ef806)
  - 31 Dec 03:52Z [#3596](https://github.com/MLHaoChang/pypsa-eur/pull/3596) (01dbd662b0)
  - 31 Dec 02:43Z [#3595](https://github.com/MLHaoChang/pypsa-eur/pull/3595) (afd1f0c6f1)
  - 31 Dec 02:03Z [#3592](https://github.com/MLHaoChang/pypsa-eur/pull/3592) (cf449f89f5)
  - 30 Dec 23:18Z [#3590](https://github.com/MLHaoChang/pypsa-eur/pull/3590) (bea8550df8)
  - 30 Dec 23:13Z [#3589](https://github.com/MLHaoChang/pypsa-eur/pull/3589) (919ebc2c3f)
  - 30 Dec 19:32Z [#3584](https://github.com/MLHaoChang/pypsa-eur/pull/3584) (30abbcc6f0)
  - 30 Dec 14:41Z [#3570](https://github.com/MLHaoChang/pypsa-eur/pull/3570) (1111b38964)

<!-- generated: end -->

## By hand: 31 December 2026, 08:00 UTC

### Landing order

- **Batch 86** (#3610): #3598 #3560. Its full test runs. Nobody pushes to these two.
- **Batch 87:** #3383 #3602 #3556 #3603 #3609 #3611 #3612. #3609 contains #3603, so the two stay together. The owner said yes to #3603, #3609 and #3611 in exactly these versions; after #3611 lands, start one macOS build by hand.
- **Batch 88:** #3306 #3607 #3600 #3447 #3604, #3315 together with #3327, #3614 after the owner's yes.
- **One after the other**, because they share `pypsa-gui/backend/services/adequacy/`: #3295, then #3314 #3328 #3331, #3473, #3497, #3276, #3304. Task 80 follows.
- #3224 before or with #3256; then #3272, then #3336. #3455 after #3383.
- **Must not land as they are:** #3385 and #3404 (a fault was found by their builder).

### Engine revision numbers

Stored results carry the number, and a new one marks them out of date. Live: **16**. Given out: 17 #3301, 18 #3497, 19 #3276, 20 #3304. #3385 and #3404 take the next free ones. The number is fixed when the batch is built.

### Decisions that wait for the owner

No question is open right now. These come when their figures are ready:

| Decision | Waits for |
|---|---|
| Yes to the new pages (tasks 13 to 17, 24) | three readers approve the clickable version first |
| Yes to #3614 in its exact version (it changes a test rule file) | its three reviews |
| Library: old and new values, ten templates before and after | tasks 76, 77 |
| Mines and ammonia: full year, or real starts of machines? | measurement in task 85 |
| Loops that judge the worst stage: which results move | first PR of task 25 |
| Data centre in stages: losses, four candidates | task 25 |
| Generators that fail to start: final table | #3385 after #3295 |
| Changed sizes of island sites | #3408 |
| Moved results of tasks 83, 84, 89, 90, 92 | each task's table |
| 14 older small questions | they go to the owner with the new pages |

### Promised to the owner

- A word on each landing, in plain sentences.
- Before and after tables before these go live: library values, transformer cases, island losses (E1-58, E1-60), generator starts, all ten templates, mines with a full year, battery defaults.
- The nightly browser test that is red: find out why.
- One trial build on macOS after #3611.
- The result of the Swiss energy file test after #3609.
- 5 January: count again how often Security was asked.
- After the new pages: less code.

### Rules in force right now

On master in `docs/agents/owner-decisions.md`, or in #3621, which brings the 56 newest rows (`git show origin/claude/coordinator-v102-1797898487:docs/agents/owner-decisions.md`, search the key):

| Key | In short |
|---|---|
| INTEGRATED-DESIGN-1 | The main idea, see `README.md` |
| ONE-PLAN-1 | One order for everything: `../integrated-tool-2026-12-31/plan.md` |
| FINISH-FIRST-1 | Finish open changes before new packages |
| ACCURACY-FIRST-1, RUNTIME-24H-1 | Right before fast; up to 24 hours for the whole chain |
| ALL-TEMPLATES-1, GENERIC-1 | Every template, the same code; a template is only data |
| SIMPLE-UI-1, EXPERT-WORKBENCH-1, NOTHING-LEFT-OUT-1 | Simple Guided, full Expert, no function of today is lost |
| DESIGN-SEND-1 | The owner sees the design only after three readers approved |
| SOLVE-YEARS-1, SOLVE-YEARS-2, FINAL-SETTINGS-1, PRE-RUN-CHECK-1 | Three ways to plan the years with every engine; one settings page and one check before the run |
| FULL-YEAR-1 | A full year wherever the run stays under 24 hours |
| OLD-PROJECTS-1 | No new code to repair old projects; there are no users yet |
| LIBRARY-INTERNAL-1, LIBRARY-CITE-1 | Values without permission for reuse stay out of the public repository; every value names its source |
| BATCH-TEST-1, BATCH-SIZE-2, SAME-TREE-1, CI-FULL-1 | Batches, see `ROLES.md` |
| APPROVAL-CARRY-1, MERGE-ONCE-1 | When an OK stays good; merge master in once, at the end |
| GATE-FILES-1, GATE-FILES-2 | Merge rules and build files need three OKs on the exact version, and the owner |
| OWN-RUNS-1, RUN-CANCEL-1 | A PR for a batch skips its own full test |
| QUIET-NEWS-1 | News in `NEWS.md`, no messages |
| HANDOVER-1, HANDOVER-2 | Everything in Git; another tool drives only when the owner says so |

Rules about models, usage and nights apply to Claude sessions only. Anything that costs money needs the owner first.

### Blocked, and why

| What | Why |
|---|---|
| Tasks 13 to 17, part of 24 | the owner's yes to the new pages |
| #3296 #3439 #3243 #3448 | they share files with task 02 |
| #3594, task 82 | #3594 takes master in now (#3352 is live); 82 also needs #3324, and that needs #3331 |
| #3390, #3437, #3335 | #3317 and #3295 first |
| Tasks 27, 28, 33 to 36, 90, 91 | task 25 |

### Not on GitHub yet

Tasks 80, 83, 84, 85 and 89 are being built in Claude's containers and have no pushed branch at this moment. Since today every session pushes at the end of each step. If a branch for one of them is still missing when you take over (`git ls-remote origin 'refs/heads/claude/*'`), start that task again from its issue file.

### What is held back

Some findings are held back from the public repository; ask the owner.

### Free numbers for new files

Plan tasks: 93. Findings: E1-67, E2-25, E3-15, E4-63, E5-35, E6-28, E8-47, E9-03.
