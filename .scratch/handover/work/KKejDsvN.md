# State note: builder, wave 4

Role: builder (took over #3447, #3315, #3327; then task 25 first half and issue 53). Session `session_01G7qCunoWixL2c8KKejDsvN`. Written 2026-12-31 about 08:00Z, updated about 08:40Z.

## Tasks and PRs

| What | Branch | Head | State |
|---|---|---|---|
| #3315 monthly demand charge scaled to a year | `claude/demand-charge-full-year` | `b73c9abebdd71ffffee4aae946158784cd751352` | ready for batch, all five OKs on this head; push nothing |
| #3327 the same in the investment case | `claude/demand-year-investment-case` | `ac702d0429f71201ea656f00ccd03eab12425380` | ready for batch (batch 88), all five OKs; push nothing |
| #3447 the solve keeps typed columns | `claude/solve-keeps-controls` | `0782fc2b4e0ce3666db9c00662efffaa9784d663` | holds #3560 @072d2cda; waits for #3560's new head, then one more join and renewals (GK app, second pass app, Security) |
| Task 25, first half (plan only) | `claude/task-25-one-path-plan` | `acc2bdd3d8d42d3fc4fe9bfbb2d632b28b4a4467` | plan corrected after the planning lead's reading; measurement script added, not run |
| Issue 53, loops judge every stage | `claude/loops-judge-every-stage` | `038c605aa00f8f686cdffc30a828942aa89f621b` | tests only, two are red on purpose; no PR yet |
| Task 25, slice 2: one way to ask for the stage count | `claude/one-predicate-for-stages` | `d9ac492bd41cb63a9ddb087f0fa2352eab8ae59c` plus two small commits not pushed yet | code and tests done for five guards, pre-push check running; PR follows |
| Task 25, slice 1: figures lock | `claude/template-figures-lock` (on #3618 @68822175) | `2f2af302d8a58d163d5d4b56e54d670bb03b354c` | inputs lock done (11 tests, 12 s); the lock of solved figures is being written |
| Join of #3327 with #3401 and #3560 (parked) | `claude/demand-year-investment-case-join-3401` | `2bc6a5f5453aa127737092e16efd64172afe011a` | not for the PR now: #3560 left the queue |

## Done

- #3447, #3315, #3327 merged with master once, conflicts solved, reviewers' asks built, reported ready for batch.
- #3315: a checked reader for the stored demand record (`lp_bindings.demand_record`), no total without a readable charge, sentences for both cases.
- #3447 joined with #3560 @072d2cda (one conflict in `services/solver_service.py`), pushed. SECURITY OK is on 0782fc2b; GK app and second pass app were asked.
- Task 25 plan, three pages, with the planning lead's corrections.
- One page on issue 53 to GK A2; answer: GO with changes (below).

## Unpublished

Nothing. The local ref `claude/demand-year-investment-case` in my container points at the parked join (2bc6a5f5); it must never be pushed. The remote is right (ac702d04).

## Next step, and what I wait for

1. Now: `tests/test_investment_case_tripwires.py`, `tests/test_template_names_in_engines.py`, `tests/test_ic_sensitivity_e2e.py` on #3327 @ac702d04, result to the merge lead (running).
2. #3447: wait for #3560's new head from the merge lead, join once, renewals.
3. Issue 53: code waits until #3317 (`claude/loops-count-feeders`) has taken in master and #3295; then merge its head into my branch. Until then tests and texts.
4. Measurement: the staged data centre as shipped and with the losses of the one-stage template (`.scratch/integrated-tool-2026-12-31/plans/measure/measure_dc_losses.py` on the plan branch; copy it into `pypsa-gui/backend/tests/`, set `MEASURE_OUT`, run with pytest).
5. Slices 1 and 2 of task 25 (figures lock; one predicate for stages), building on the repair of the figures script that another session makes.
6. Two small PRs the coordinator holds the description of.

## Findings that are not on GitHub

- Issue 53, read on master 20b89ef8: the per-stage rule exists (`enough_draws.draw_plan(every_stage=True)`); the Monte Carlo study and loop pass it (`eh_study.py:736`, `mc_loop_runner.py:368`), the two resize loops don't (`coupling_loop_runner.py:512`, `margin_loop_runner.py:659`). The controller reads the word at `coupling.py:439`.
- GK A2's conditions: per stage the worse word of the two ends by `lole_verdict._RANK`, with the same word the one with more hours (not `stages_at_both_ends`); `site_shortfall.out_of_reach` asks each stage; every place where the search reads horizon hours (next step, plateau, nearest iterate, the sentence that no setting helped) reads the worst stage's hours a year; an iterate that misses may stop drawing once one stage misses, the text then says "misses the goal in <stage>"; the warnings at `coupling_loop_runner.py` 64 to 68 and 128 go too; the result says that one margin for all stages need not be the cheapest plan, and a setting per stage becomes its own issue; "Replaces:" the average rule. Extra tests: stages of unequal length (5 years at 5 h, 15 years at 1 h, goal 4: not met); each stage worse at another end; feeders alone above the goal in one stage; one stage equal field by field for both loops, with and without batteries.
- Staged data centre: the four candidates are on offer, one unit per planning year, built by the same helpers with the same size per unit, price and failure data as in one stage (`eh_templates.py:1276-1312`). Its losses are 1.0 because the investment case refuses a connection with losses (`finance_case._lossy_poc`).
- `tests/template_figures.py solve` stops at the wind and solar template with `validation_failed`; another session repairs it.

## Decisions that reached me after the first note

- The staged data centre reads "fail" in every stage on master (18.09 hours a year from the one site transformer); the coordinator says it is known and the lock pins it with that reason.
- DC-LOSSES-1 (owner): the staged data centre gets the losses of the one-stage one, after slices 1 and 2: first a finance slice (bill on the metered import), then the template values. Measured: `plans/measure/dc-staged-losses.md` on the plan branch @f965ffb4 (cost 470,630,806 to 476,755,013, nothing else moves).
- Slice 2: which guards ask for periods, and how, is listed in the draft of the PR text; guards in files that #3317 and #3295 change wait for them.

## Measurements and local test results

- `python tests/template_figures.py solve <dir> <8 templates>` on #3401 @8259b633 and on the parked join 2bc6a5f5: all figures of the eight templates equal.
- The same on master cf449f89 and on #3327 @ac702d04: equal. Total cost: eh_datacenter 48,127,671; eh_datacenter_staged 630,881,504; eh_h2_hub 7,775,921; eh_h2_hub_staged 170,231,480; eh_ammonia_staged 176,431,536; eh_microgrid 3,574,237; eh_microgrid_staged 46,127,512; eh_concentrator_staged 235,073,117.
- Parked join: `pytest tests/test_finance_case_monthly_items.py tests/test_finance_case_switched_off.py tests/test_site_boundary.py`: 110 pass. On its state before #3401: `tests/qa_investment_case.py` 260 of 260, `tests/qa_commercial_lp.py` 30 of 30.
- #3447 @0782fc2b: `pytest tests/test_stopped_solves.py tests/test_solve_keeps_typed_topology.py`: 72 pass; `scripts/coord/prepush.sh`: PASS (two mapped steps cut at 600 s without a failure). `git merge-tree` with #3401 @8259b633 on top: clean.
- `pytest tests/test_loops_judge_every_stage.py` on 038c605a: 1 pass, 2 fail as meant.

## Files only I should change at the moment

`pypsa-gui/backend/tests/test_loops_judge_every_stage.py`; the plan file `25-one-calculation-path.md`. The loop runners stay with #3317 and #3295 until those are in.
