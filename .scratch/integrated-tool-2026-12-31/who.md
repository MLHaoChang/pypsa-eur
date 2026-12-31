# Who does what, and when

31 December 2026. The coordinator keeps this file. The tasks are in `issues/` (112, each with what, done when, functions, builder track and reviewers), the open changes in `open-changes.md`, the order in `plan.md`.

## Roles

| Role | Does | Who |
|---|---|---|
| Coordinator | Gives out tasks, keeps this file and the board, watches the weekly usage, asks the owner | as today |
| Planning lead | Orders and plan answers for all A and B tasks | as today |
| **Page lead (new)** | Orders for all C and D tasks; one owner for the shared page parts; compares `functions.tsv` with master before a page is built | own session since **31 December** |
| Merge lead | Landing order inside the waves of `open-changes.md`; batches | as today |
| Engine, app, grid, finance, security reviewers and second readers | as today, plus a second engine gatekeeper (GK A3) and a second reader (SP20) since 31 December; each task names its own | as today |
| **Design check (new)** | Every new page against the approved pictures and `design-rules.md`: look, one place per input, nothing left out, both modes, the assistant's part. Replaces the UX reading for these PRs, so that no PR is read twice for the same thing, and posts its verdict as `UX OK @<full sha>` or `UX NOT OK @<full sha>`, because the merge check knows no other word for a page. The UX reviewer keeps the pages of today | starts with the first page PR |
| **Proof runner (new)** | After each step of the order: one template from the start page to the report in both modes, and the long case. Writes faults into the owning task, builds nothing | starts with step 3 |

## Builder tracks

One session per track. It takes the track's tasks in number order and starts the next one when the first is approved.

| Track | Tasks | Starts |
|---|---|---|
| Checks | 2 | **31 December** |
| Shapes, two sessions | 4, 7, 9, 11 and 5, 8, 10, 12 | **31 December** |
| Page frame | 13 to 16 | as soon as the owner has approved the redrawn design pages |
| Views | 6, 17, then 18 to 22 | **31 December**, the map session, after its example sites |
| Open changes: today's builders, and six new sessions for the four waves of `open-changes.md` | 3 | **31 December** |
| Assistant | 23, 24, 31, 66 to 68 | as soon as possible; needs 14 |
| Library | 76 to 78 (79 is with the assistant) | review by seven helpers runs since **31 December**; corrections as soon as the findings are checked |
| Scenarios | 37 | as soon as possible; needs 11 and 12 |
| Start and projects | 42 to 44 | 5 January; needs 14 |
| Templates engine | 25 to 28 | 5 January; 26 starts **31 December** with a new session |
| Reliability | 29 | 5 January; issues 37, 47, 49, 04 and 51 stay with their builders of today |
| Search | 30, 81, 32 (the first PR of issue 39 on 5 January, before 25 and 29) | after 29 and 25 |
| Existing equipment | 34, 35 | after 25 |
| Years and energy | 80, 33, 36 | after 25; with issues 05 and 06 |
| Guided steps 1 to 8 | 45 to 49 | 47 after 14 and 8; the rest after 20, 25 and 34 |
| Guided steps 9 to 14 | 50 to 52 | after 14 and 29 |
| Site area | 40, 41 | after 6, 25 and 34 |
| Money | 38, 39 | after 33 and 34 |
| Expert | 60 to 65 | after 20 |
| Results, grid hand-over | 53 to 59 | after 20 and 30 |
| New templates | 69 to 71 | last |
| Fuel on site | 82 | now, with the hand-over of #3324; best its builder |
| Process sites | 83, 84, 90 | 83 now; 84 after the owner's answer; 90 after 25 |
| Full year | 85 | measurement now; mining after #3416; the rest after 25 |
| Cooling in a transfer | 86 | plan now, code after the fifth fault of task 2 and #3594 |
| Needs from counts | 87 | now |
| Library, second session | 89, 92 | now; 92's PR 2 after 77 |
| Groups of loads | 88 | after 25 and 29, with track Reliability |
| Plant for a lender | 91 | after 25, with track Money |
| Several years | 93, 95, 96, 98 | 93 now (new files only); 95 after waves 1 and 2 and task 25's slice 3; 98 with 26 |
| Several years: measurement | 94 | now, with track Full year (85's PR 1) |
| Several years: loops, search, result | 97, 99, 100 | 97 with track Reliability; 99 with track Search; 100 with track Money |
| Check before a run | 101, 102 | 101's PR 1 now (new file only), with track Checks; 102 after 101 and the owner's answer |
| Calculation settings | 103 | with track Guided steps 9 to 14, after the owner's yes to the design; before 52's slice 4 and 63 |
| Scenarios together | 104, 106, 107, 108, 112 | 104 and 106's PR 1 now (new files only); 112 after 104; the rest as `plan.md` says |
| Scenarios (table, compare) | 105, 109 | with track Scenarios (37): 105's PR 1 now (new files only); 109 after 12 |
| Scenario pages and assistant | 110, 111 | 110 with track Start and projects (43); 111 with track Assistant |
| Proof | 72 to 75 | last; the runs after each step from step 3 |

## Rules of the hand-over

1. A builder reads `plan.md`, its task file, the spec it names and `design-rules.md` for pages, then writes a plan of at most one page. The lead and the named reviewers answer it before code is written.
2. Before opening a PR the builder checks `open-changes.md`: a listed change in the same files lands first or is folded in.
3. The PR names its task file; the task's `Status:` becomes `done (#PR)` in the same PR.
4. Reviewers answer once per version, all points together. The merge lead takes a PR when every named reviewer said OK to this version, or an OK carries to it by the merge rules (APPROVAL-CARRY-1). Gate files need the exact head.
5. A finished track closes its session with a short hand-off in its task file.
6. Security also reads every PR that adds or changes a route, an upload or import, an export, a stored file or access rights, whether the task names it or not. A page that only calls existing routes with the same data needs no such reading.

## Usage until the reset (5 January, 01:00 local time)

56 % on 31 December, 02:30Z. One package costs about 0.7 % with its reviews. Changes under way go first. Checks, Shapes and Views start now; Page frame starts with the owner's approval of the design pages (31 December: "for review and approval"); the second group (23, 24, 37) starts as soon as the tasks it needs are on master (USAGE-FULL-1, 31 December: no usage gate, no stop at 80 %).

## Small packages added since (planning lead, 31 December)

- **Loops judge every stage** (issue 53, `.scratch/integrated-design/issues/53-loops-judge-every-stage.md` on claude/reliability-network-spec; STAGE-GOAL-1): builder of track Checks, after the five faults and once #3317 is on master. Same reviewers.
- **No "reached" on averaged time steps** (issue 52): first PR of the Reliability track, after claude/fine-step-weights and #3583.
- **The island with losses and ratings** (E1-60, rank A, then E1-58; `.scratch/engine-check-2026-12-22/issues/` on claude/coordinator-v104-1797911074): wave 3b, which has #3408 (same place in `services/solver/island.py`). First check what #3408 already solves of E1-60. Short plan to GK A3; sizes in the island templates can change, so before and after goes to the owner before it lands.
