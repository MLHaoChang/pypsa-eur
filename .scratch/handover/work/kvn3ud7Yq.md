# Planning lead (6), integrated design: closing note

Session session_01G7qCukW1hawXxkvn3ud7Yq. 31 December 2026, about 11:15Z. The coordinator takes the planning over.

## Where everything is
- Plan and tasks: `.scratch/integrated-tool-2026-12-31/` (this branch). Mine: 82 to 92, `template-inputs.md`, the lists "From the review of all templates" at the end of 20 tasks.
- Older issues 01 to 53 of the integrated design with all measurements, spec, cost path, hand scripts (`repro/`): `.scratch/integrated-design/` on `claude/reliability-network-spec`. `order.md` there points to the one plan. 54 and 55 are on #3635's branch.
- No PR of my own, no product code. Unpublished: nothing worth keeping; the raw results behind the tables in issues 38 and 47 stay in the scratchpad, the tables and scripts are in Git.

## Answered in this last step
| Question | Answer | Where |
|---|---|---|
| Task 09: record can't be written; the sentence `UNDO` | both as GK A2 asks | task 09 |
| Task 25 slice 3 | GO after #3661 and #3637, seven conditions | task 25 |
| Task 76 step 2, revised plan | GO, three points | below |
| Issue numbers 54 and 55 | free, keep them | - |
| Fault 3 (#3653): 7 to 25 s instead of 3 to 7 s | fine: accuracy before speed. Not fewer windows | - |

**Task 76 step 2:**
1. Own-site solar upkeep: the plan names 2,330 EUR/MW a year beside today's 12.6 EUR/kW, which is 12,600 EUR/MW, more than five times as much. Read unit and row again at the source before it goes into the table.
2. The inverter's life: table both ways, as planned; never 2.9 % upkeep and a second inverter together without saying it.
3. Money factor 1.2562 or 1.2573: take the one the pack's rows carry, name the difference.

## Read of tasks 93 to 103 (several years, check before a run)
Read by me: `solve-years.md`, 93 to 97 in full or nearly. 98 to 112 not read. They fit the plan. Two points:
- 97: tightening one stage's limit can move building into an earlier stage only with a look ahead or all years together. Stage by stage, an early stage may block a later one (space, a unit offered in the first stage only). The loop then has to say so, not go on.
- 95, 97 and 99 wait for task 25 slice 3 or issue 53. 93 and 94 can start at once.

## Open plan questions
1. **Task 85:** on a full year process units may lose real starts and stops (#3416). PR 1 measures it. If both can't be had within 24 h, it is an owner question for mining and ammonia, with the figures.
2. **Task 04 of the shapes, GK GridSpine's rule** for gaps in a recording is with #3655.
3. **Verdicts that turn** from the unit-trip fault (task 02, fifth) and from 86 go to the owner first.
4. **Issue 52** (no "reached" on averaged time steps): no builder. #3583 is on master; it waits for the time-step PR #3602. Then first in track Reliability.
5. **Issue 53**: with eR6JHCau, waits for #3317.
6. **Issue 47 PR 1** (off-grid rows in the integrated design): after #3635; its follow-ups 54 and 55 belong to the same builder.
7. **Issue 39 PR 1 and issue 37 slice 3** both raise the record version (`contracts.SCHEMA_VERSION`): the second takes the next number.
8. **Staged goal:** every stage must reach it (STAGE-GOAL-1).

## No builder when I last knew
82 (best whoever takes #3324), 86, 88, 90, 91; issue 52. The first to start: 82, then 86, because they mislead today.

## Known limits of my work
- The 51 points of the template review were checked by search and reading on 01dbd662, nothing was run. Rows without a code place in `template-inputs.md` are the readers' words.
- Older figures in issues 30, 38 and 47 were measured before the new library prices; measure again before an owner decision rests on them.
