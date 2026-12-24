With size limits per period, the solve builds an asset in stages, one per build year. The cost breakdown charged every stage from the first period on. Each stage now costs from the year it is built until it retires, and the breakdown's total equals the solve's objective.

Example (2 MW from 2030, 3 MW more from 2035): the total was 43.15 above the objective, now it is equal. None of the nine templates has limits per period, so none of their figures moves.

**What changes**
- One place says how much of an asset stands in a period: `period_utils.active_period_years` counts the share in service, from `stages_of`.
- The cost breakdown, the statistics table and the objective check read a view of the network in which each stage is a row of its own (`periodized_cost_view(..., stages=True)`). The solved network keeps its rows.
- The Compare economics, the asset economics and the value flows use the same share. Compare had a walk of its own over the stages; that is gone.
- The curtailment in the statistics table counts what stands in each period, not the full size from the start.
- A stage with a shorter life costs less per year, not less to buy: the upfront figure keeps the asset's price per MW.

**Tests**
- `test_stage_capital_build_year.py` compares every surface with the objective, and the breakdown with the same system written out as one plant per stage.
- The breakdown's total equals the objective on all nine templates.
- Mutants: 30 of 32 killed. The two that survived change no figure: one removes a shortcut, the other showed a line without effect, which is now gone.

**Not here**
- The cost per kg of hydrogen and ammonia follows by itself once #3232 is in; the later of the two adds a test for it.
- The finance case refuses limits per period, as before.
- #3247 (E1-13) builds on the same branch; the later one merges by hand.

Builds on #3218. Issue: `.scratch/finance-engine/07-stage-capital-from-build-year.md`. Pre-push: @PRE@.

Session: session_01G7qCuk1cuLb7ZqLowbYGKD

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCuk1cuLb7ZqLowbYGKD
