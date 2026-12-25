## Changes proposed in this Pull Request

Process units (ammonia synthesis, mills, flotation) are planned with real starts and stops by default (E1-30, part 2). Until now a plan could run such a unit "half on", below its minimum load, and only a check afterwards said what that hid. Builds on #3213 (merged).

```text
solve a plan with process units
  on/off solve, to 0.01 % (options ranked in a study: 0.1 %)
  if it stops over 2 % away, at an unknown distance, or without a plan
    solve the old method for its sizes, run those sizes with real starts, keep the cheaper
  if no plan with real starts is found
    the user's own plan or the study's main plan: the old method, and the report says so
    a solve that is compared with a plan: no result, with the reason
  solve once more with the on and off hours fixed: the prices
```

- The user's own simulation, every solve of an Energy Hub study, the sensitivities and the comparison site of an investment case use the plan's method. A plan without a readable record of its method asks for a new run before anything is compared with it.
- Costs closer than the plans' own gaps decide nothing: redundancy, levers, frontier knee, front, supply systems and the design map say so.
- Results says on every tab how the plan was made, as a warning when it is without real starts. Before a study starts, the Run block and the Expert readiness say that it can take hours, with the number of plans.
- An untouched MIP gap reads "Automatic" (0.01 % with process units, 1 % otherwise).
- The study report says how the plan was made and how far it is from the best one. An investment case says how far the gaps can move its NPV, whether that reaches past zero, and which process unit the site as it stands does not run, when and why. After a plan without real starts its comparison site gets the start and stop check.
- Prices leave out the cost of starting a unit, and of one more unit bought in whole numbers; the Prices tab and the hydrogen and ammonia cost notes say that. If the second solve costs more than the first, no prices are shown. No cash line of an investment case is priced at these prices.
- New switch in Solver settings, "Plan process units with real starts and stops", on by default. Off gives the old method.
- A plan over every hour of a year, and rolling or year-by-year solves, keep the old method.
- Plans of these sites from before read as out of date.

### The nine examples (8 % WACC, before tax)

Seven are the same to the cent: plan, comparison site, sizes, NPV, IRR and every yearly cash line.

| | Plan cost, EUR | Site as it stands, EUR | NPV, EUR | IRR |
| --- | --- | --- | --- | --- |
| `eh_datacenter` | 49,051,406 | 47,174,332 | -20,907,562 | -6.1 % |
| `eh_datacenter_staged` | 470,502,500 | 461,707,430 | -7,172,797 | -5.2 % |
| `eh_h2_hub` | 6,461,640 | 8,780,783 | 1,223,428 | 8.2 % |
| `eh_h2_hub_staged` | 119,132,694 | 127,627,775 | -6,564,474 | 7.0 % |
| `eh_microgrid` | 3,470,746 | 3,851,075 | 3,133,537 | 13.9 % |
| `eh_microgrid_staged` | 38,304,608 | 90,257,556 | 34,475,169 | 21.4 % |
| `eh_ipp_hybrid` | -14,071,779 | none | 37,105,569 | 11.2 % |
| `eh_ammonia_staged` | 124,500,486 → 126,552,248 | 198,491,108 → 201,941,846 | 46,734,410 → 47,132,332 | 20.6 → 19.9 % |
| `eh_concentrator_staged` | 185,374,833 → 186,079,294 | 274,516,395 → 274,806,853 | 55,992,371 → 55,705,031 | 23.4 → 23.3 % |

Ammonia's yearly cash, with the reason for each group of years: `.scratch/real-starts/nine-examples.md`. Its existing 50 t tank came with an earlier change and is on both sides.

### Time

| | Solves | Each | Together |
| --- | --- | --- | --- |
| Ammonia, plan | 1 | 131 s | 131 s (before: 48 s) |
| Ammonia, default study, all at 0.1 % | 9 | 28 to 466 s | 18 min |
| Concentrator, plan | 1 | 1 h, its limit; 0.10 % reached | 1 h (before: 49 s) |
| Concentrator, a ranked option | 1 | about 9 min | |
| Concentrator, every stage on | about 24 | 24 min + 23 × 9 min | about 4 h (estimate) |
| The same if every solve takes all the time it may, and the fallback's second solve as well | up to 30 | their share | 24 h, the study's deadline |

The solves of a study share one deadline of 24 hours (RUNTIME-24H-1). A solve whose limit the app chose gets at most an equal share of the time that is left, halved for the fallback's second solve, so what quick solves leave goes to the later ones. The main plan aims for 0.01 % and stops at its share, 24 minutes with the usual 30 solves; it passes 0.1 % on the way, and the report shows the gap it reached. A plan on its own keeps its hour. A limit the user set stays as it is. Solves without whole numbers have no limit, but the time they take comes off the later shares.

Measured on four cores. On the concentrator the finer gap costs an hour and finds no better plan than 9 minutes at 0.1 % did (186.04 million EUR).

## Evidence

- Pictures from the real app on the ammonia template: `.scratch/real-starts/shots/`.
- **Before:** the ammonia plan runs its synthesis below the minimum load in some hours and costs 124.5 million EUR.
  **After:** it runs at or above its minimum load or not at all, and costs 126.6 million EUR. `test_a_unit_below_its_minimum_stays_off_and_the_relaxed_method_is_a_setting` shows both on a small site.
- Pre-push check passes on 37a6d666 (two long backend steps were cut at 10 minutes without a failure).
- Wide backend run before the last merge of master: 14,076 passed, 2 failed. One listed the allowed settings and names the new one now. The other, `test_a_failing_fork_leaves_the_others_records`, read "stopped" for "failed" once; its file passes twice alone and this branch does not touch that code.
- All frontend tests, also before that merge: 13,992 passed, 1 failed because its file was being edited during the run; it passes since.
- Browser journeys of ammonia (119 s) and the concentrator (167 s) pass **with the switch off**: with real starts a study does not fit their 300 s. `test_energy_hub_templates_e2e.py` asks for the old method on these two sites for the same reason. The default is covered by `test_real_starts_plan.py`, the ammonia template test and the runs above.
- After the merge of #3213 and master f3af7ee1, eight of the nine examples were solved again: the same figures as in the table. The concentrator's are from before that merge.
- Mutants on the changed lines of the four new or changed solver and report modules: every one that changes a figure, a method or a refusal is caught. What survives:
  - `real_starts.py`: boundaries at equality (`<=` and `<` at the 2 % threshold, at the cost tolerance, between two plans of the same cost); guards for a solver that reports a status and value that contradict each other; the default solver name and empty options; the island's early return, which `test_process_uc_solve_path.py` covers.
  - `process_uc.py`: the year base and other committable units, covered in `test_eh_concentrator_staged.py` and `test_process_uc_solve_path.py`; `or 0` on a missing limit.
  - `process_plan.py` and `starts_flags.py`: boundaries at equality (1e-6, 1 million EUR), guards for an empty record, a unit that the plan or its flows do not have.

## Merge danger

**Door:** two-way. **Blast radius:** sites with process units: longer solves, higher and truer costs, stored results out of date.

Not in here:
- The tornado does not mark a swing smaller than the gaps.
- Plans of gas turbines alone, without process units: a second PR.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [ ] The description is human-written and any AI-generated content is marked. (Written by Claude Code.)

Session: session_01G7qCumJauB8SHUCiqkYBko

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCumJauB8SHUCiqkYBko
