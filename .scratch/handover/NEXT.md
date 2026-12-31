# The next steps, in order

31 December 2026. The driver keeps this page by hand. Details: `../integrated-tool-2026-12-31/plan.md` (order and reasons), the task register (stages), `MASTER-STATUS.md` (landing order).

## Now, until about 5 January

**1. Land what is approved.** It waits for nothing but the full test.
   1. Look at batch 87 (#3624): green means `premerge.sh`, merge, tell the builders of its eight members, start one macOS build by hand.
   2. Fix #3383 and #3602 (one failing guard each, see `MASTER-STATUS.md`), with new approvals for the new lines.
   3. Open batch 88 from what is approved then: #3301, #3600, #3604, #3315 with #3327, #3614 once the owner said yes to its exact version. #3447 waits for #3560's new version.

**2. Bring the reliability changes in, one after the other.** They share files in `pypsa-gui/backend/services/adequacy/`, so the order is fixed: #3295, then #3314 #3328 #3331, #3473, #3497, #3276, #3304.
   1. Get #3295 its missing reviews; it also repairs a slowdown that is live today.
   2. The builder of #3314 merges #3295's landed version in, once.
   3. #3385 and #3404 stay out until a failed start counts on top of the outage rate; then a before and after table to the owner.

**3. Task 02, checks that can pass wrongly.** They come before the grid changes that share their files (#3296 #3439 #3243 #3448).
   1. Finish #3606 (a cable without a loading figure).
   2. Read the task file: for each of the other four, check that the fault still exists on master.
   3. One PR each, starting with a test that passes wrongly today.

**4. Shared shapes, tasks 04 to 12.** One description of a unit, the years, a connection, a need and a result, used by all engines.
   1. #3607 (unit) lands with batch 87; then #3608 (years) and #3613 (branch).
   2. Then 07, 08, 09 and 10; then 12.
   3. They only read today's stored data; nothing moves in any result.

**5. Get the owner's yes to the new pages.** Tasks 13 to 17 and part of 24 wait for it.
   1. Redraw the clickable version after the last remarks of the readers (`../one-template-2026-12-30/design-rules.md`, last section). New since: a page "Calculation settings" before Calculate, the choice of three ways to plan the years, one check before the run.
   2. Three readers try it again: a beginner in Guided, an engineer in Expert, and a first-click test with at least 9 of 10 right.
   3. Only when all three approve does the owner get it (owner decision DESIGN-SEND-1).

**6. Library, tasks 76, 77, 89, 92.**
   1. Land #3604 and #3605.
   2. Put the reviewed values by region into the library (`../library-review-2026-12-31/`).
   3. Before anything goes live: old and new values and the ten templates before and after, to the owner.

**7. Measure, tasks 80 and 85.**
   1. 85: time and memory of a full year per template, and of the three ways to plan the years.
   2. 80: one ammonia and concentrator plan with stores filled before the delivery.
   3. The table goes to the owner: for mines and ammonia, a full year and real starts of machines may exclude each other (#3416).

## From 5 January

**8. Task 25, one calculation path for all templates.** The base of most later tasks. Plan: branch `claude/task-25-one-path-plan`.
   1. First a PR of its own: the sizing loops judge the worst stage, not the average. Table to the owner.
   2. Measure the losses and the four candidates of the data centre built in stages; table to the owner.
   3. Then slices 1 and 2 of the plan.

**9. Task 29, reliability base,** after task 03's reliability changes, 07 and 08.
   1. Issue 37 (what stands on which switchboard section, #3547), then 02 and 04 of `.scratch/integrated-design/` on branch `claude/reliability-network-spec`.
   2. No "reached" on averaged time steps (issue 52).
   3. Then the rest in the order of `plan.md`, package B5 a.

**10. Page frame and views, tasks 13 to 22,** once the owner approved the pages.
   1. 13: shared parts (colours, rows, cards, tables, charts), and the test that every input has a screen (16).
   2. 14: frame with step list, mode switch, undo, lock.
   3. 17, then 18: realistic models, then diagram and map as two views of one site.

**11. Three ways to plan the years (tasks 93 to 100, 103) and one check before the run (101, 102).** Overview: `../integrated-tool-2026-12-31/solve-years.md`.
   1. 93 and 101 can start now: the three ways in one place with a test of every engine; every engine in the one list of checks.
   2. 94 measures time, memory and cost of the three ways, with 85. The owner then chooses the default.
   3. 95 after 25, then 96 and 97; 98 after 26; 99 after 30.

**12. Many scenarios, calculated together (tasks 104 to 112).** Overview: `../integrated-tool-2026-12-31/scenarios-together.md`.
   1. 104 and the first PRs of 105 and 106 have nothing in the way.
   2. They are kept free for the moment, as a possible first piece of work for Codex. Don't start them without asking the coordinator.
   3. The rest follows 37 and 43.

## The large phases after that

| Phase | Tasks | First actions |
|---|---|---|
| **Search:** least cost for a goal, on every site, with grid checks | 30, 81, 32, 31 | Issue 39 first; one conversion of money years; then the search ranks by cost |
| **Years, growth, existing equipment, any energy** | 33 to 37 | 34 after 25; then 33; 36 with its own goal per need |
| **Guided** | 45 to 52 | 47 (time series editor) first; then 45, 46, 50 |
| **Expert** | 60 to 65 | 60 (diagram, tree, properties) first |
| **Money and site area** | 38 to 41 | Every year solved for the investment case; then one money result |
| **Results and reports, files for the grid operator** | 53 to 59 | 53 (the answer first), then its detail pages |
| **Assistant** | 23, 24, 66 to 68, 79 | 23 (which page you are on), 24 (panel) |
| **New templates:** port, industrial plant, truck charging | 69 to 71 | Only data, no new code; sources first |
| **Proof** | 72 to 75 | Each template from start page to report in both modes; comparison with outside tools |
| **Less code** | after the new pages | Remove old pages, doubled code and tests that repeat each other; each removed test names the one that covers it |

After all that the owner reviews every input by hand (PARAM-REVIEW-1; `.scratch/parameter-review/` on branch `claude/coordinator-v104-1797911074`).
