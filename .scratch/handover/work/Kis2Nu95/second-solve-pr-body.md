Closes # (if applicable).

## Changes proposed in this Pull Request

**E1-39, second part** (the first is #3311). HiGHS can call a plan the cheapest that isn't, or say that no plan exists where there is one. #3311 switched presolve off for solves with whole-number decisions. That is not enough: 1.14.0 is also wrong without presolve, in three small plants found since. This PR moves to **HiGHS 1.16.1** and solves **every model with whole-number decisions a second time without presolve**, then compares the two.

`pixi.lock` changes: HiGHS in all four platforms, and on Windows also the C++ runtime packages that 1.16.1 needs.

### What a run does now

1. The first solve runs with the user's settings, the second without presolve and with the first plan as its start.
2. Both plans are checked against every row, size and whole number of the model.
3. A contradiction is one of two things: a plan costs less than the other solve says any plan must cost, or only one solve says that no plan exists. The cheaper plan first gets exact whole numbers, and the cost it then has counts.
4. On a contradiction the run stops, names what the solves answered, and stores no result. A step of the campus joint optimisation is first solved again without presolve; the result names each such step.
5. Otherwise the cheaper plan is kept. Results › Summary says that the second solve found no contradiction, or that it could not finish or compare. It never says that a plan is proven.
6. Both solves share the user's time limit, or 24 hours without one. If the second has no time left or doesn't finish, the first plan stays and the page says so. A lower bound that the second solve has by then is still compared.

The step in which HiGHS looks for symmetries is left out of the second solve: without presolve it ignores the time limit (more than 9 minutes at 1 second left, for a full year with 4 slow modules). The answers of all plans below are the same without it.

### How often it matters

| Solver | Wrong answers in random small plants at gap 0 |
|---|---|
| 1.14.0 with presolve | 18 of 10,200 |
| 1.16.1 with presolve | 3 false "no plan exists" in 10,700 answers, 4 of 300 seeds on that plant, all caught, 0 of 300 with presolve off |

The largest difference between answers that agreed, SCIP's among them, was 0.000000002 of the cost; the comparison allows 0.000001 of it plus 0.01 in money. `scripts/compare_highs_scip.py` repeats the comparison, with SCIP if it is installed; the case with three modules (cost 551, 1.14.0 often says more) runs there at 100 seeds.

Tests hold each known wrong case: five with presolve, three without (one of them, 14 quarter hours, in two orders of its assets), and a 48-hour plan on which 1.14.0 and 1.15.1 crash.

### Where it applies

linopy builds every HiGHS model of the app, so the one place where it calls HiGHS is wrapped. That covers: the main solve in all its ways (whole, with losses, all periods, period by period and its check of sizes already set, windows), the CO₂ cap search, process units on or off (its worker processes too), island survival, the grid-sizing, margin and energy-cap loops, the island and operational-gap solves, the rolling solve in `gridspine`, the campus joint optimisation, and what the assistant starts. Workflow scripts outside the app are not touched.

### Time

Solver alone, app's gap of 1 %, 1.16.1, quiet machine with 4 cores, three seeds (the last four rows one seed):

| Model | Columns | 1.14.0 without presolve (master) | First solve | Second solve |
|---|---|---|---|---|
| Microgrid with on/off sets | 1,837 | 0.1 s | 1.3 s | 0.1 s |
| Data centre with on/off sets | 5,161 | 1.8 to 2.5 s | 7.4 to 9.9 s | 0.3 s |
| IEEE 39 buses with on/off units | 2,112 | 0.7 to 1.6 s | 0.7 to 0.9 s | 0.1 s |
| Concentrator, process units on/off, all stages | 38,113 | 20 to 26 s | 29 to 37 s | 4 to 5 s |
| Ammonia, process units, check of a window | 5,377 | 10 to 19 s | 5 to 9 s | 10 to 13 s |
| Ammonia, process units on/off, all stages | 16,142 | 34 s | 29 s | 35 s |
| Year with 4 slow modules (#3333), as a whole | 52,560 | 38 s | 46 s | 7 s |
| Year with 8 slow modules (#3333), as a whole | 52,560 | 28 s | 21 s | 5 s |
| Year with 4 slow modules, module by module, gap 0.05 %, limit 900 s | 157,684 | out of time | out of time | no time left: "not checked" |

Whole run in the app, without and with the second solve: microgrid, data centre and H2 hub unchanged (no whole numbers); concentrator 21 and 22 s; ammonia 52 and 62 s; ammonia with its process units strictly on or off 27 and 87 s, where the second solve also finds a plan 0.007 % cheaper. A loop repeats such a run. The grid-sizing loop and the campus joint optimisation take under a second more in their tests. Leaving out HiGHS's parallel search saves no time.

On the IEEE 39 plant the solves with and without presolve end at costs between 2,060,689 and 2,062,679, all within the allowed 1 % of the same lower bound, 2,053,177. That is no contradiction.

### Tests

SUITES

The solver's fault has not been reported outside; the owner decides that.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [ ] The description is human-written and any AI-generated content is marked. (AI-generated)

Session: session_01G7qCumALoLRn49Kis2Nu95

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCumALoLRn49Kis2Nu95
