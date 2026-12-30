<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 50 The campus study checks that the site lasts the outage asked

Status: being built (session_01G7qCuj5Bw3gjpEgwZsVM9V, branch claude/issue50-outage-check); order has GO from GK GridSpine (30 December), plan read by them
Size: S to M, a PR of its own, in gridspine and the app's report
Review: GK GridSpine (method, plan first), GK app (tables, old runs), UX (sentences)
Blocked by: #3352 (fuel tank as an input), which changes the same function; #3541 is on master

**Fault** (planning lead; confirmed by GK GridSpine, 30 December): the backup requirements ask the site to carry its critical load for `sustained_h` without the grid. Only the plan's ride-through row holds that. The campus study checks it in E4 alone, the start from a dead bus ("ups_bridged"). On a site with "seamless" or "planned" only, nothing checks it. Where the plan holds no reserves (sizes fixed and not enough, or the rule off), the batteries can be too empty and the frequency check still passes. #3541 closes the false "pass" with the words "not checked"; this issue brings the check.

**What is there already**
- `services/solver/island.py`: the row (`Island-deficit`, `Island-power`, energy over `sustained_h`), `_ride_through_row`, `_battery_room`.
- `island_hourly.csv`: `shortfall_mw`, `shortfall_mwh`, `ride_through_mwh`, for every scenario.
- `gridspine/static/frequency.py`: E4 compares them (`e4_ups_bridged`).
- `services/adequacy/island_survival.py`: solves the plan again with the rows. It answers whether the sizes can hold them, not whether the stored dispatch does.

## Conditions

1. **A check of its own in gridspine,** per hour of the stored dispatch: does the site carry its critical load for `sustained_h` from this hour, with the `genset_redundancy_n` largest units out? For "seamless" and "planned". E4 keeps its own comparison and doesn't change.
2. **The two columns as they are must not simply be compared** (GK GridSpine). They are wrong in both directions:
   - `ride_through_mwh` counts only grid-forming stores. Which of the `ride_through_storage` count, and when, is in the plan.
   - `shortfall_mwh` leaves out the island's losses.
   - The power limit is missing: in no hour of the window more than the batteries' rating.
   - The plan's row ignores the battery's lowest level, the table respects it. The check respects it; the row follows with condition 9.
3. **Hours in which the connection is open don't apply:** the plan runs without the grid there already. They read "does not apply", never "passed".
4. **Fuel:** where `fuel_autonomy_h` is entered, the fuel store is checked or named as not checked. Reuse `services/solver/island_fuel` (#3290), no second rule. Two cases read "pass" today with no word about fuel in the verdict (GK GridSpine, 30 December, on #3541 @43d4f88b):
   - The reserves are held, but a fixed tank is too small for `fuel_autonomy_h`. Only the solve's log says so. That is a known failure: the verdict fails, with the fuel that is missing.
   - "ups_bridged" is studied and the reserves are not held: E4 judges the time, nothing judges the fuel. So the fuel is checked for every scenario, also where E4 does the rest.
5. A window longer than the rest of the period: as in the plan's row (it wraps where the stores do, else it stops).
6. **Results:** short in an hour = that hour fails, with the MWh or MW missing. A value that isn't known = "not judged". Both count in `hour_verdicts`, in `campus_island_verdict.judge` and in `mg_frequency`. With the check in, the "not checked" words of #3541 go for the runs that have it.
7. **Not a frequency failure:** no frequency cut and no search for grid-forming settings follows from it. The way out is named: more stored energy, another genset, or a shorter time asked.
8. Runs from before read "run the campus study again", through the existing rule marks. No stored figure changes.
9. **The plan's own row takes the lowest level too** (GK GridSpine), or the solve says "held" and the check "fails" for one plan. In `Island-energy`, level x size comes off each store, as `_battery_reserve_rows` does for its rows, also where the size is a variable; a level per hour is refused by name, as there. Rare: the app has no field for a lowest level of a StorageUnit, only an imported column brings one. Out of date: only stored plans with the island limits on and a ride-through store with a level above 0; one solve rule.

**Result on the examples** (builder, 30 December): time and power fail in none of the four. Fuel is asked for 24 h everywhere and has no source in the model. Decided already by the owner:
- Data centres: gas by pipeline, assumed (DC-GAS-SOURCE-1), no tank. Fuel is open until the user states that the pipeline holds; then "pass".
- Microgrids: an assumed tank of 570 and 920 MWh (FUEL-TANK-1 to 3, #3352): "Reached, if the tank holds ... (assumed)", neither pass nor failure, until the size is entered.
- `fuel_check` gets the same arguments as the plan's own call of `_fuel` (tank, delivery, carried, pipeline), and #3352's words.

## Tests, each with a mutant that fails it

By hand: critical load 10 MW, losses 0.2 MW, two gensets of 6 MW, one out, 4 h asked: 4.2 MW and 16.8 MWh are missing. Grid-forming battery of 5 MW and 25 MWh, lowest level 10 %, 20 MWh in it, discharge efficiency 0.95: it gives 16.625 MWh, so **the hour fails by 0.175 MWh.**

- Mutants: losses left out (16.0 MWh, passes); lowest level ignored (19 MWh, passes); no genset out (passes).
- The battery with 4 MW and enough energy: fails by 0.2 MW. Mutant: energy only.
- 3 h asked (12.6 MWh): passes.
- The plan's row, same battery at 10 %: at least 16.8 / 0.95 + 2.5 = 20.18 MWh in it. Mutant: level left out (17.68 MWh). With level 0 nothing changes, to the last digit.
- The solve rule: a plan with a level above 0 reads out of date, one with level 0 doesn't.
- Reserves held, a fixed tank for half of `fuel_autonomy_h`: fails. Mutant: only the log says so.
- "ups_bridged" alone, reserves not held, the same tank: fails on fuel while E4 passes. The tank's content not known: not judged.
- An hour with the connection open: does not apply. Mutant: counted as passed.
- Stored energy not known: not judged.
- "planned" alone and "seamless" alone: both checked. "ups_bridged" alone: E4 as before, to the last digit, and the fuel beside it.
- Data centre and both microgrids as they are on master: the hours that fail or are not judged stand in the PR. **If one of these examples fails, that goes to the planning lead first,** before the check goes live.

**Not in it:** any purchase that follows from a failed hour.
