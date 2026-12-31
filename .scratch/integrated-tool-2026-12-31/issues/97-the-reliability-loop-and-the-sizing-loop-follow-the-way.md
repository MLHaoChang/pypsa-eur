# The reliability loop and the sizing loop follow the way

Status: ready-for-agent
Blocked by: 95 PR 1; wave 2 of `../open-changes.md` (#3170 and 26 more touch the three loop files); issue 53 (loops judge every stage); task 29's first PRs
Size: 2 PRs, about 700 lines each
Can start before the new pages: yes, after its blockers; no page

Owner, 31 December 2026: SOLVE-YEARS-2. Facts: `../solve-years.md` (master 20b89ef806). Builder track: **Reliability**. Led by: planning lead. Reviewed by: GK A2, SP18, GridSpine.

## What

- **Reliability loop** (`adequacy/coupling_loop_runner.py:297`): refuses both stage-by-stage ways because its lever, the limit on energy not supplied, was refused. After task 95 the lever works per year, so the loop runs: each round plans all stages in the chosen way, the simulation judges every stage (issue 53), and the limit of the stage that misses the goal is tightened.
- **Sizing loop** (`adequacy/sizing_loop_runner.py:210`, `:683`): today it always solves all years together and says so in one line under the result. That is a different answer from the one asked for. It takes the way from the project. On a reduced year it refuses any site in stages (`:503`): the reduction is done per stage. With linked sample days (`:166`) stage by stage links the days inside each year.
- **Margin loop**: works; only its report was partial (closed in task 95). One test here.

The three loops read the way through `planning_way.way_of`, and call one shared "plan once in the chosen way" function, which is the one `run_simulation` uses. No loop keeps its own solve.

## Done when

- Each loop, each way, on the long case: reaches the goal or names the stage that can't reach it.
- The line "the loop sizes one full-horizon LP" is gone; the result names the way that was used.
- Before and after for all templates (all use "all years together" today): no figure moves.

## Tests

The matrix rows of task 93 turn from expected failure to pass. Mutant: the loop ignores the project's way.

## Not in it

The search of the integrated design (task 99).

## Before a staged site can be started from the app (GK A2, 31 December, on #3699)

#3699 (CX-072) is groundwork: the app's own buttons start the sizing loop on a reduced year, and there a staged site is still refused. Before that refusal goes:

- [ ] (Now in #3699 itself, asked by the second reader.) The column "Total cost (€ per year)" and the warning "EUR a year" say "whole plan" for a staged project (487 million EUR would read as a yearly cost).
- [ ] The smoothing battery is bought by stage, or the result says that it isn't. Staged data centre: today one of 27 MW / 27 MWh in 2027 at the 2035 size, 15.6 million EUR over the plan; three steps of 9 MW cost about 11.8 million EUR.
- [ ] The figures of the staged data centre before and after go to the owner.
