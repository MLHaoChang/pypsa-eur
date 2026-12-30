# The cover of a plant of modules costs more than it has to

Status: done
Severity: major
Rank: A
Review: GK A
Area: solver (follow-up of issue 33, found in its review)

## Evidence

GK A solved the same small random sites twice: with a plant of modules, and with every module as an on/off unit of its own, which is exact.

| Case | Sites solved | Too dear on average | At most |
|---|---|---|---|
| No ramp limit, cover or reserve | 80 | 0 % | 0 % |
| Ramp limit, cover | 64 | 7.6 % | 43 % |
| Ramp limit, reserve | 72 | 0.7 % | 6 % |
| Plant built as a link, no ramp limit, cover | 34 | 3.6 % | 20 % |
| Plant built as a link, no ramp limit, reserve | 40 | 0 % | 0 % |

The percentages are of the whole cost of the plan. No plan was cheaper than the exact one.

## What is wrong

With a ramp limit the lost module counts at its full output, and what the others can add in time is counted at the least. For a plant built as a link the lost module always counts at its full output. ACCURACY-FIRST-1 allows a simplification only where data is missing or the full model takes too long.

## Wanted

- Exact rows where the modules have outputs of their own (stages 2 and 3, `module_units.add`): each module's response is at most its own room and its own ramp, they add up to the plant's, and the loss is that module's output.
- The same for a plant built as a link.
- Stage 1 never asks for more than the exact rows, or its bound is no bound.
- A full year is measured.
- The sentences about the extra cost go from the results page and the guide.

## Found later

A start-up or shut-down limit holds some modules lower than the others. The simple rule didn't know that: a reserve could be too small and the plan too cheap, or the cover found no plan where there was one.

## Done

Equal modules share the output evenly at best, so the loss is what they give and add together over how many run. Modules that start or are about to stop are a group of their own. This is exact for any number of modules. Where a ramp limit makes the outputs hang together from hour to hour, the rows read the modules' own outputs.

## Three solves

HiGHS finds a first plan for the exact rule late: for a year of hours, none within an hour. So a solve with the cover first looks for a plan that covers the most a module can give (`cover_start`). That plan always fits the exact rule. A second solve improves it under the exact rule with the same number of modules per hour: that leaves few decisions, and takes seconds for four weeks of hours. The exact solve starts from the result.

- The first solve takes at most half of the time limit, the second at most half of what is then left. Without a limit it is what the run has left (`run_deadline`).
- A second plan that is no cheaper, or does not fit the exact rule, is left out.
- Status, cost, bound and gap are those of the exact solve. If the first solve finds no plan, the exact one runs without a start.
- A start that does not fit the exact rule is left out, and the log says so.
- Other models, and other solvers, are solved once.
- A second solve as a check (E1-39, part 2) repeats the exact solve only. It needs no start of its own: it can start from the exact plan.

PyPSA's whole-number variables have no upper limit. HiGHS then fills gigabytes of memory as soon as it has a plan. The cover states how many modules can run, start or stop.
