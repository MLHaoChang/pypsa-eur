# claude/loops-judge-every-stage

Goal: issue 53 (`.scratch/integrated-design/issues/53-loops-judge-every-stage.md` on `claude/reliability-network-spec`), owner decision STAGE-GOAL-1: the coupling loop and the margin loop judge the goal in every stage and take the worst one. Reviewer: GK A2 (plan answered "GO with changes"), then second pass.

## Done

- `tests/test_loops_judge_every_stage.py`: a staged plan that passes on the average and misses from 2035 on; a short hard stage beside a long easy one; both loops must draw with `every_stage=True` (these two are red on purpose); three tests of `worse_stages`.
- `services/adequacy/lole_verdict.worse_stages(first, second)`: per stage the worse word of two candidates for the bad end, with the same word the one with more hours a year. Not wired in yet.

## Next step

Wait until #3317 (`claude/loops-count-feeders`) has taken in master and #3295; merge its head into this branch (merge commit). Then:

1. `coupling_loop_runner.py:512` and `margin_loop_runner.py:659`: pass `every_stage=True` to `site_shortfall.draw`.
2. `joint_ends.worse_end`: for a staged plan combine the two cases with `worse_stages`; the plan's word is the worst stage's.
3. `coupling.py:439` (no goal in the metrics): `lole_verdict.stage_verdicts` with `lole_verdict` as the judge.
4. `site_shortfall.out_of_reach`: ask each stage; feeders alone above the goal in one stage stop the search and name it.
5. Every place where the search reads the horizon's hours (next step, plateau, nearest iterate, the sentence that no setting helped): the worst stage's hours a year against the goal.
6. An iterate that misses may stop drawing once one stage misses; the text then says "misses the goal in <stage>".
7. Texts: take out `LOOP_JUDGES_THE_AVERAGE` (runners, `run_gates.py`, the assistant's texts) and the warnings at `coupling_loop_runner.py` 64 to 68 and 128; add that one margin for all stages need not be the cheapest plan. Stored loop results of staged projects read out of date.
8. Say in the PR what `frontier_loop_runner.py` and `sizing_loop_runner.py` do. Write an issue for a setting per stage.

Tests still to write (GK A2): each stage worse at another end, through the loop; feeders alone above the goal in one stage; one stage: the record equal field by field for both loops, with and without batteries; a stored result from before reads out of date. Then both loops on all staged templates before and after (plan kept, cost, worst stage): to the coordinator before anything goes live, and the head to GK A2.

## How to test

From `pypsa-gui/backend`: `python -m pytest tests/test_loops_judge_every_stage.py tests/test_adequacy_margin_loop.py tests/test_adequacy_coupling_endpoint.py tests/test_adequacy_enough_draws.py -p no:cacheprovider`.

## Half done

`tests/test_loops_judge_every_stage.py::test_both_loops_ask_for_every_stage` fails until step 1.
