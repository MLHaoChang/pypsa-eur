## Changes proposed in this Pull Request

Process units (ammonia synthesis, mills, flotation) are planned with real starts and stops by default (E1-30, part 2). Until now a plan could run such a unit "half on", below its minimum load, and only a check afterwards said what that hid. Builds on #3213 (merged).

```text
solve a plan with process units
  on/off solve, to 0.01 % (0.1 % on the long window and for options ranked in a study)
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
- An investment case's sensitivities say how far the gaps reach, and which steps move the NPV by less.
- A very small purchase of product equipment, under 1 % of all purchases together, no longer takes the LCOE away: whether it is bought is chance within the gap.
- New switch in Solver settings, "Plan process units with real starts and stops", on by default. Off gives the old method.
- A plan over every hour of a year, and rolling or year-by-year solves, keep the old method.
- Plans of these sites from before read as out of date.

### The nine examples (7 % WACC as shipped, before tax)

These figures are of an older master; later changes to the finance case moved some of them on both sides. Before: master 8f0f1df47. After: this branch with that master. Seven are the same to the cent: plan, comparison site, sizes, NPV, IRR and every yearly cash line.

| | Plan cost, EUR | Site as it stands, EUR | NPV, EUR | IRR | LCOE, EUR/MWh |
| --- | --- | --- | --- | --- | --- |
| `eh_datacenter` | 48,127,671 | 46,190,439 | -20,924,962 | -5.4 % | none |
| `eh_datacenter_staged` | 470,630,806 | 461,553,864 | -7,566,699 | -4.5 % | none |
| `eh_h2_hub` | 6,461,640 | 8,780,783 | 9,130,180 | 8.4 % | none |
| `eh_h2_hub_staged` | 119,132,694 | 127,627,775 | 306,790 | 7.0 % | none |
| `eh_microgrid` | 3,470,746 | 3,851,075 | 4,013,874 | 14.2 % | none |
| `eh_microgrid_staged` | 38,395,785 | 90,257,556 | 40,456,899 | 21.6 % | none |
| `eh_ipp_hybrid` | -14,071,778 | none | 55,783,190 | 11.6 % | 54.82 |
| `eh_ammonia_staged` | 124,500,486 → 126,552,248 | 198,491,108 → 201,941,846 | 55,510,449 → 56,285,315 | 20.7 → 19.9 % | none |
| `eh_concentrator_staged` | 185,374,833 → 186,045,748 | 274,516,395 → 274,806,853 | 64,617,640 → 64,350,333 | 23.6 → 23.5 % | 60.83 → 60.80 |

Ammonia's yearly cash, with the reason for each group of years: `.scratch/real-starts/nine-examples.md`. Its existing 50 t tank came with an earlier change and is on both sides.

### Time

| | Solves | Each | Together |
| --- | --- | --- | --- |
| Ammonia, plan | 1 | 131 s | 131 s (before: 48 s) |
| Ammonia, default study, all at 0.1 % | 9 | 28 to 466 s | 18 min |
| Concentrator, plan, to 0.1 % | 1 | 28 min | 28 min (before: 48 s) |
| Concentrator, its comparison site, to 0.01 % | 1 | 197 s | |
| Concentrator, sensitivities of the investment case | 10 plans and their sites | up to 30 min + 197 s | about 5 h (estimate) |
| Concentrator, a study with every stage on | about 24 | 23 to 30 min | about 10 h (estimate) |
| The same if every solve takes all the time it may, and the fallback's second solve as well | up to 30 | their share | 24 h, the study's deadline |

A study and its solves share the 24 hours of the run (`run_deadline`, RUNTIME-24H-1). The main plan comes first and has its hour, because every option is compared with it. The others share what is left equally, halved for the fallback's second solve, so what a quick solve leaves goes to the later ones. A limit the user set stays as it is. A relaxed solve has no limit, unless it buys something in whole modules.

Measured on four cores. On the concentrator a target of 0.01 % took its whole hour and found no better plan than 0.1 % did.

## Evidence

- Pictures from the real app on the ammonia template: `.scratch/real-starts/shots/`. The study report is drawn from the answer of a real study (9 solves, 17 min 34 s on a busy machine); its redundancy table and the supply systems card are examples.
- **Before:** the ammonia plan runs its synthesis below the minimum load in some hours and costs 124.5 million EUR.
  **After:** it runs at or above its minimum load or not at all, and costs 126.6 million EUR. `test_a_unit_below_its_minimum_stays_off_and_the_relaxed_method_is_a_setting` shows both on a small site.
- Pre-push check passes on eefa9fc5 (two long backend steps were cut at 10 minutes without a failure). This PR lands in a batch, so its own full CI is skipped; the wide runs below stand in until the batch's test.
- Wide backend run on this branch with master 8f0f1df47: 7,904 passed, 2 failed. Both were lists that name every solve function and every solve rule; the new names are on them now.
- All frontend tests with the same master: 14,429 passed.
- Browser journeys of ammonia (119 s) and the concentrator (167 s) pass **with the switch off**: with real starts a study does not fit their 300 s. `test_energy_hub_templates_e2e.py` asks for the old method on these two sites for the same reason. The default is covered by `test_real_starts_plan.py`, the ammonia template test and the runs above.
- Plan, comparison site and investment case of all nine examples were solved on both sides after the merge of master 8f0f1df47: the table above. The later master 21fe9b3ec, merged since, changes none of them with the old method.
- On the long window the relaxed cost is no lower bound: `test_on_the_long_window_the_relaxed_cost_is_no_lower_limit` has a site whose relaxed plan costs more than the best real one.
- Mutants on the changed lines of the four new or changed solver and report modules: every one that changes a figure, a method or a refusal is caught. What survives:
  - `real_starts.py`: boundaries at equality (`<=` and `<` at the 2 % threshold, at the cost tolerance, between two plans of the same cost); guards for a solver that reports a status and value that contradict each other; the default solver name and empty options; the island's early return, which `test_process_uc_solve_path.py` covers.
  - `process_uc.py`: `test_process_uc_rules.py` pins the method, precision and time limit of every setting; one is left without effect (0 is already the unset limit).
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

### After the reviews of 29 December (head 6de7a992)

Master cf449f89 is merged; twelve files were joined by hand, both sides kept: `eh_review.py`, `eh_study.py`, `front.py`, `frontier.py`, `levers.py`, `redundancy.py`, `process_uc.py`, `solver_service.py`, `test_eh_front_stage.py`, `template-journeys.mjs`, `EhReferenceDesignPanel.test.tsx`, `FrontierPanel.tsx`. In `solver_service.py` the plan with real starts is now held to the reserves for running without the grid like every other full solve (`held_reserves.solve`, new on master).

GK A's four asks:

1. **Ring.** Each solve of a search in a ring asks for real starts only (`real_starts.searches_for_real_starts_only`). A search that finds no plan runs once more, as a whole, without them (`relaxed_plan_of`). The sizing loop does the same. Test site: demand of 1 t/h, no lost-production generator; before, the relaxed plan won at 960.04 with the line at 2.67 MVA; now the line is built with 3 MVA at 960.05 and the unit is off or at 4 MW.
2. **Modules.** `process_uc.may_fall_back` is false where the relaxed method would be linearised and a committable unit has modules. A plan that was found stays with its gap; none in time says so. The switch "without real starts" keeps master's refusal. Tests: 3 x 4 MW with and without a ramp limit, each with a plan far from the best one and with none in time.
3. **Gap after stages.** `module_stages` keeps the proven bound of its last solve per model (`proven_bound`), and `real_starts.solved_gap` reads it. Tests: finished with the starts given, finished by the search, out of time, and a later plain solve forgets it.
4. **Time.** Each solve of a search takes its limit from the time the run has left (`process_uc.options_for_next_trial`); the user's own limit stays. A round of the sizing loop calls `plan_uc` once, so its search counts as one of the study's solves.

Security's four places: `solve_validity._is_gap` (a finite number from 0 to 1, a whole number too large for a float included), `real_starts.gap_eur` (finite or none), `process_plan` (a check that can't be read counts as not checked), `starts_flags.reach`, `real_starts.too_close`. Tests in `tests/test_real_starts_stored_values.py`.

UX: the three new paths in plain text use ">" (UX-RULES-1122).

### After the reviews of 31 December (head 0823886e)

Finance's asks: a stored gap above 100 % is kept (`solve_validity._is_gap`, any finite number from 0 up to 1e9), and a plan that fell back without a stored gap has none (`applied_gap`). A damaged stored gap leaves the ranking of two options open (`real_starts._stored_gap` gives `UNKNOWN_GAP`); only an absent one counts as 0. This is the engine gatekeeper's ask too.

The engine gatekeeper's three asks:

1. **Ring.** A first search that ends without a built plan (`built_rings.NoPlan`) counts as "no plan with real starts", and the second search runs (`real_starts.first_search`, used by the solve and the sizing loop). The reason stored is the limit at which a solve of the first search stopped, if one did. Tests: the ring with the new line limited to 2 MVA, the same with a trial that runs out of time, and the helper alone.
2. **Held reserves.** With the reserves held, the plan first asks for real starts only, with the reserves and then without them, and falls back to the plan without real starts only when both find none. Each of these solves takes its limit from the time the run has left. Test: the site of `test_held_reserves.py` with a process unit. Not changed: a solve with the reserves that stops at its time limit is not tried again without them; the reserves are let go only where the solver proves that no plan exists, as before.
3. `test_mip_price_readers.py`: master's `solver/unsolved_hours.py` is on the list of files that show no price.

The second pass's five asks:

1. A finished plan for which the solver reports no gap counts as the gap that was asked of that solve (`real_starts.reached_gap` reads the record's own options), not as 0.1 %; where that can't be read, the ranking stays open. A plan stopped at an unknown distance has no applied gap (`solve_validity.applied_gap`).
2. The precision of the NPV counts every year of the case: each solve's gap in EUR is scaled by the case's years over the years the plan models (`starts_flags.flags`, not discounted, so it errs on the wide side). The figures in the table below grow with it. Finance chose this scaling. The text reads "can move the NPV by about X, before tax". Where the site's cost is shared between several parties (a board split, or assets of more than one owner), the case has a flag and a sentence of its own: how much of the remaining gap falls on this party is not known.
3. to 5. Tests: the comparison site's own gap, the record's gap when written and when read, and the rounding of the fixed on/off values.

Session: session_01G7qCumW1EjKMH9VUN6b8zK

After the reviews of be05bbc9: a record that can't be read is not a plan known to be exact (the reader of a plan's gap answered "exact" for it); a gap that was asked is read with the same check as a gap that was reached; tests for a plan in periods, a plan whose years can't be counted and an unknown gap with the case's years. Mutants on the lines new since 0823886e: `solve_validity.py` 3 of 3 caught; `starts_flags.py` and `real_starts.py`: every survivor of the first run got a test (a plan in periods, years that can't be counted, an unknown gap with years, which trial of a search is named as the reason), except three guards in `real_starts.reached_gap` that no readable record can reach (`applied_record_of` already refuses a solver that is no text and options that are no table). `solver_service.py` and `sizing_loop_runner.py` were not run through mutants: their tests are live solves.

### Ammonia's end value, master cf449f89 against this head (Finance, 31 December)

With real starts the plan builds later and larger, so more value is left at the end; without the end value the NPV falls by 0.74 million before tax and 1.10 million after tax.

| Asset (bought, life, years left) | Base, master → head | Value at the last year, master → head |
| --- | --- | --- |
| `solar_new_2035` (2035, 40 y, 30) | 8,942,870 → 10,430,481 | 7,993,565 → 9,323,263 |
| `h2_storage` (2027, 30 y, 12) | 2,837,017 → 6,025,485 | 1,626,477 → 3,454,443 |
| `nh3_tank` (2027, 20 y, 2) | 60,865 → 44,578 | 9,018 → 6,605 |
| `electrolyser_new_2030` (2030, 25 y, 10) | 49,274,671 → 47,349,119 | 26,859,485 → 25,809,872 |
| `electrolyser_new_2035` (2035, 25 y, 15) | 28,151,828 → 33,738,318 | 20,666,230 → 24,767,268 |
| Sum | | 57,154,776 → 63,361,452 |

| EUR | master | head |
| --- | --- | --- |
| NPV before tax | 58,216,518 | 59,315,855 |
| NPV after tax | 38,118,194 | 38,399,499 |
| NPV before tax, without end value | 41,306,482 | 40,569,488 |
| NPV after tax, without end value | 25,359,572 | 24,255,365 |

Reached gaps on this head: plan 0.0060 %, site as it stands 0.0098 % (0.01 % asked of each, both finished); together 27,383 EUR, the precision the case states. On master both solves are linearised and have no such gap.

### The concentrator with one hour (this head, 31 December)

`eh_concentrator_staged`, limit one hour, on a free machine with two cores. The solve stopped at its time limit, and the app says so itself. It found its best plan after 624 s.

| | This head |
| --- | --- |
| Plan cost | 186,309,390 EUR |
| Lower bound | 185,865,996 EUR |
| Gap (0.1 % asked) | 0.238 % (443,394 EUR) |
| Site as it stands | 274,799,199 EUR, gap 0.0024 % |
| NPV before tax | 67,500,362 EUR (49,520,019 EUR without the end value) |
| NPV after tax | 45,233,838 EUR |
| LCOE, nominal (from head be05bbc9, which ends at the same plan cost) | 70.14 EUR/MWh |
| How far the gaps can move the NPV, before tax, as the case states it | about 450,093 EUR |

One hour doesn't always reach the 0.1 % asked for; another machine found a plan 0.14 % cheaper in the same hour (186,048,397 EUR, gap 0.081 %, NPV 67,747,368 before and 45,446,321 EUR after tax, on head 0823886e). The difference doesn't come from the code: head 0823886e on the first machine ends at the same plan as this head (186,309,390 EUR, gap 0.235 %).


### The join with master 951c152f

Three files were joined by hand.

- **`results/baseline.py`:** master keeps a solved comparison site for the same inputs (#3695). The kept site now brings its check with real starts along, and a plan made without real starts never gets the site of one made with them, or the other way round. Tests: a reused and a fresh site give the same flags, gap, NPV and other figures, for both kinds of plan.
- **`eh_study.py`:** both notes of the outage ranking stay.
- **`template-journeys.mjs` (gate file):** master's table with its limits and times; ammonia and the concentrator keep the switch "without real starts" that this PR gives them, so a journey fits its time.

Three tests the second pass asked for: the precision counts all years of the case, a site shared between several parties says so, and with the reserves held each further solve gets only the time that is left.

https://claude.ai/code/session_01G7qCumW1EjKMH9VUN6b8zK

---
_Generated by [Claude Code](https://claude.ai/code)_
