DRIVER: Claude

# Where master stands

The line shows which tool drives. It changes only after the owner has said so in writing; the owner's word counts, not the line. The part between the markers is written by `tools/handover.py`; the rest is kept by hand.

<!-- generated: begin -->

Read from GitHub on 01 January 2027, 03:09 UTC by `tools/handover.py`.

- **master:** `bab0341b5ee4b11cf852d72d3122dcadedf04776`
- **Open pull requests:** 118, and 17 old drafts
- **Batches open:** [#3762](https://github.com/MLHaoChang/pypsa-eur/pull/3762) Merge batch 97: campus costs, comparison site losses, project checks and undo @a1c24d961d; [#3758](https://github.com/MLHaoChang/pypsa-eur/pull/3758) Merge batch 96: growth over years, reports, workbooks and documents @19eae0e811
- **Last landings on master:**
  - 01 Jan 02:42Z [#3752](https://github.com/MLHaoChang/pypsa-eur/pull/3752) (bab0341b5e)
  - 01 Jan 00:04Z [#3743](https://github.com/MLHaoChang/pypsa-eur/pull/3743) (951c152ff7)
  - 31 Dec 23:58Z [#3739](https://github.com/MLHaoChang/pypsa-eur/pull/3739) (c8aecf96ee)
  - 31 Dec 20:27Z [#3726](https://github.com/MLHaoChang/pypsa-eur/pull/3726) (0a0a2c9c35)
  - 31 Dec 17:45Z [#3697](https://github.com/MLHaoChang/pypsa-eur/pull/3697) (c0985aa59a)
  - 31 Dec 15:35Z [#3687](https://github.com/MLHaoChang/pypsa-eur/pull/3687) (6811403487)
  - 31 Dec 15:12Z [#3686](https://github.com/MLHaoChang/pypsa-eur/pull/3686) (05fac5e497)
  - 31 Dec 11:59Z [#3646](https://github.com/MLHaoChang/pypsa-eur/pull/3646) (11a3511381)

<!-- generated: end -->

## Checked by hand: 31 December 2026, 07:57 UTC

- **master = `20b89ef806e219aab608e0b5f63d857996340b6e`**, live since 07:06 UTC. Its own full test still runs (eight server parts open, nothing failed). The two versions before it (`01dbd662`, `afd1f0c6`) passed in full; `cf449f89` (batch 82) had one failed server part, and the versions after it are green.
- **Last batch live: 85** (#3599): #3468, #3352, #3597.
- **Batch in test: 87** (#3624), version `16d6562bef3006e0cdcdd2ee1300462cff679932`, on master `20b89ef8`. Nobody pushes to its members:

| Member | What | Exact version |
|---|---|---|
| #3598 | Server tests spread evenly over the eight parts | `a657a9cfa96e1917a87242f7931a19d2d68fee69` |
| #3306 | Every generator stays within its reactive power limits | `08db73d8da76139537e4eec12c7698e2b53dc796` |
| #3607 | Shared shape: unit | `62ee4318393f7d37febece18f102ee823fcdb044` |
| #3556 | The island against two outside tools | `45a68b639ce81e7dd3426b855bd800bf9ed65a6e` |
| #3603 | Four test workers per machine (owner said yes to this version) | `a4c3cfba03be5c16f672cf817b51ea227afbe9e4` |
| #3609 | Swiss energy file from a cache; contains #3603 (owner said yes) | `1bd096dbc937d663d88ded6435c4e1e07e1a3e20` |
| #3611 | macOS test over five machines (owner said yes) | `dc005063d45e639cb703383850d34a89121800f9` |
| #3612 | Memory model is asked for again | `49052933f22505bd2f1962d7640471bf758d4ab8` |

After it lands: one macOS build by hand (#3611), and look at the Swiss file's test (#3609).

### Batches that never landed

Their branches stay; never merge them or build on them. Full list with reasons: `../merge-batches/LIST.md`.

| Batch | PR | Why |
|---|---|---|
| **86** | #3610 | #3560 makes the sensitivity analysis several times slower: a test that took about a minute took 425 seconds and one was cut at its limit of 300. No figure is wrong. #3598 went on to batch 87 |
| 79, five tries | #3573 #3575 #3578 #3581 (then #3584 landed) | a member got a new version, or broke a test that its own run had not shown |
| 80, 81, first tries | #3580 #3582 #3585 #3586 #3588 (then #3589, #3590 landed) | built on a failed batch 79; a test name; a pinned checksum |
| 74, 75, 76 | #3562 #3565 #3566 | a gate file would have landed in a version nobody reviewed; content landed with 77, 78 |
| 71 | #3554 | a study took too long; landed as 78 |
| 67, 64, 63, 60 | #3533 #3529 #3527 #3518 | two members disagreed, or a member broke tests; landed later in other batches |
| 58, 56 | #3513 #3511 | their content went live with the next batch |

Closed documents PRs that must not be merged: #3616 and #3621. #3623 replaces both.

### Known faults and corrections that are owed

| What | State | Next |
|---|---|---|
| **#3560**, ageing of solar and wind | withdrawn at `072d2cda`, too slow | reuse the extra solves where a step can't change how the site runs; Finance reads which steps those are; then new reviews. #3315 with #3327, and #3295, land before it |
| **#3383**, cables in their years of service | not in a batch at `74738c12` | `tests/test_template_names_in_engines.py` fails: an engine file names a template. One small fix |
| **#3602**, steps longer than an hour | not in a batch at `6034c8c8` | `tests/test_investment_case_tripwires.py` fails: the finance package may not load the solver. One small fix |
| **#3385, #3404**, starts that fail, losses | out of the queue | failed starts count on top of the outage rate; then the owner's table |
| Slowdown in the reliability simulation | on master since #3368 | #3295 repairs it. Its version `290baf48` contains the closed batch 86, so it can't land as it is: its content comes back on a version without #3560 (the merge lead speaks of its successor) |
| Nightly browser journeys | red on master since 30 December | probably an old test, not the app; a proof in the browser is still missing |
| Loops judge the average of the stages, not the worst | on master: a pass may be wrong | first PR of task 25, table to the owner |
| Five checks that can pass wrongly | on master | task 02; first PR #3606 |

### Landing order

1. Batch 87.
2. Next, once each has all its approvals: #3301, #3600, #3604, #3315 together with #3327, #3614 (needs the owner's yes), then #3383 and #3602 with their fixes.
3. One after the other, because they share `pypsa-gui/backend/services/adequacy/`: **#3295, then #3314 #3328 #3331, #3473, #3497, #3276, #3304.** Each takes master in once, just before it lands. #3385, #3404 and task 80 follow.
4. #3560's new version after #3295 and #3315 with #3327.
5. #3224 before or with #3256; then #3272, then #3336. #3455 after #3383. #3390 after #3317, then #3437. #3343 after #3331, then #3391. #3508 after #3497.

### Engine revision numbers

Stored results carry the number; a new one marks them out of date. Live: **16** (`pypsa-gui/backend/services/adequacy/engine_revision.py`). Given out: 17 #3301, 18 #3497, 19 #3276, 20 #3304. #3385 and #3404 take the next free ones. The number is fixed when the batch is built; reviewers then look at that one line.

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
| Default way to plan several years (SOLVE-YEARS-3) | task 94 measures the three ways |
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

### Rules in force

See `OWNER-DECISIONS.md`.

### Blocked, and why

| What | Why |
|---|---|
| Tasks 13 to 17, part of 24 | the owner's yes to the new pages |
| #3296 #3439 #3243 #3448 | they share files with task 02 |
| #3594, task 82 | #3594 takes master in now (#3352 is live); 82 also needs #3324, and that needs #3331 |
| #3390, #3437, #3335 | #3317 and #3295 first |
| #3401 #3447 #3547 #3430 #3269 | they contain #3560's withdrawn version: wait for its new one, or take it off |
| #3385, #3404 | a fault their builder found: a failed start must count on top of the outage rate |
| Tasks 27, 28, 33 to 36, 90, 91, 95 | task 25 |

### Work that is only in a session's container

See `ACTIVE-SESSIONS.md` and `work/`.

### What is held back

Some findings are held back from the public repository; ask the owner.

### Free numbers for new files

Plan tasks: 113. Findings: E1-67, E2-25, E3-15, E4-63, E5-35, E6-28, E8-47, E9-03.
