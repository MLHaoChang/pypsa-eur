<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Issue 04 (P2a): how often the load is interrupted, plan

23 December 2026, by the planning lead, for GK A2. Read against #3136 @17b67e41 (`services/adequacy/mc.py`, `rare_outages.py`, `critical_feeders.py`). No code yet. **Measured** = `repro/outage_frequency.py`, throwaway.

## In short

1. **An interruption is a change from supplied to short.** Counted per year and period, on the same draws as hours and energy.
2. **The ruling in condition 5 is not enough once there is a battery.** Leaving out what is short in the week's first hour works without one. With one, the week starts with a full battery while the outage is already running; the battery runs empty a few hours later and that looks like a new interruption. Measured: eight times too many.
3. **A run-in cures both.** The hours before the week are simulated too, from the same outage paths continued backwards, and nothing in them is counted. One week was enough in every case tried.
4. **The run-in also changes the hours short:** today's figures are too low with a battery. That is E4-35, which already has a builder and GK A2's GO; the start of the week is built once, there, and issue 04 uses it (question 2).

## Measured

One unit, constant load, one week, 2 million draws in the first two rows and 300,000 in the others. "Formula" is exact for a battery that is full when the outage starts.

| Failures a year, repair, battery | Formula | Week starts full | Run-in 1 week | 2 weeks | 4 weeks | Hours a year: full start / run-in 1 week |
|---|---|---|---|---|---|---|
| 1 in 65 years, 1,178.5 h, none | 0.0154 | 0.0156 (0.124 with hour 0 counted) | 0.0160 | 0.0151 | 0.0161 | 18.3 / 18.2 |
| the same, 4 h | 0.0153 | **0.123** | 0.0157 | 0.0149 | 0.0163 | 17.8 / 18.1 |
| 0.5, 48 h, 4 h | 0.458 | 0.578 | 0.475 | 0.458 | 0.452 | 21.1 / 22.8 |
| 6, 24 h, 4 h | 4.98 | 5.56 | 4.98 | 4.96 | 4.97 | 117.5 / 119.3 |
| 0.5, 48 h, 24 h | 0.301 | 0.340 | 0.311 | 0.308 | 0.292 | 12.0 / 15.1 |
| 0.5, 48 h, 120 h | 0.040 | 0.019 | 0.042 | 0.041 | 0.044 | **0.44 / 1.95** |

95 % ranges: ± 0.0013 in the run-in columns of the first two rows, ± 0.015 to 0.02 in rows 3 and 5, ± 0.06 in row 4, ± 0.005 in row 6. By formula the last row has 1.9 hours a year.

## Method

**The run-in.** A two-state chain in its long-run state has the same hazards read backwards. So the past of every unit, feeder and common-cause event is drawn from its state in the first hour, on a random stream of its own. The paths inside the week do not change by a bit, and neither do today's figures. Load, sun, wind, planned outages and store sizes in the run-in are those of the end of the same week or year, as the model repeats it. Stores start full at the beginning of the run-in.

- **Length:** one week, or longer until the largest store can empty and fill twice. The result is compared once with twice the length on every template.
- **Blocks:** every investment period has its own. A jump in the time index inside a period (several sampled weeks) starts a new block, with its own run-in.
- **An outage that must occur** (`with_certain_outage`, #3136): the past depends only on the state in the first hour, so the same run-in holds.

**Counting.** A step that is short after one that was not is one interruption. It counts as often as its step stands in the year: `weight / step length`. On steps that are not one hour, `_follow_step` finds the changes inside the step, so a battery that runs empty within a step counts too.

**One interruption or two?** An outage that lasts through two nights with sun between them interrupts the load twice, and counts twice. "One outage is one event" (network issue 03) means: one unbroken interruption is never split because a switch, a store or a step boundary lies in it.

**Which load.**

| Subject | Short when |
|---|---|
| All load | the hub or any separated pocket is short (the union, as the hours) |
| Critical load | its own pocket is short, or the hub's shortfall is larger than the load there that is not critical. That critical load is cut last is an assumption, named. Beside it the count if every shortfall of the hub reached it, as the upper end |

Without a load named critical: "does not apply", with the reason.

**Closed-form feeders** (`compose`, pockets that are not simulated): interruptions a year = product of the feeders' unavailabilities x the sum of 1 / repair time x 8,760, only in hours with load. Added to the count, without taking off the overlap: on the safe side, named.

**The range.** Counts are few and their weights differ, so the gamma interval for weighted sums of issue 01, condition 5, not the normal one. Fewer than 10 draws with an interruption: no estimate alone, only with the upper end. A unit drawn too rarely (`rare_outages`): its chance x the upper end of the count in a run where its outage is certain. With issue 34's groups, the same groups.

**Short and long.** Steps of one hour cannot show an interruption of minutes. All counted ones are "long"; the short ones read "not judged", never 0. The boundary is a setting, 3 minutes, EN 50160; the builder looks up the clause. Voltage dips and switching times come with the network issues 02 and 03.

**Effects of known size** (issue 01, conditions 9 and 12) have a rate as well as hours. Upper end only: number of connections x (1/650 + 1/1,000) a year, 0.0036 per breaker that alone feeds a load, 0.05 per source bus for a false trip, the sum of branch rates x 0.01 for a breaker that fails to open. For cooling: 3 pairs of 3 units, about 0.016 a year, calculated with 1 failure a year and 24 h each. Named as assumed.

## Interface

`services/adequacy/outage_frequency.py`, no template name:

```python
def interruptions(inputs, *, draws, seed, critical=None, run_in_h=None, stop_event=None) -> dict
# per subject and period: per_year, range, hours_per_year of the same run, draws with one, notes
```

In `mc.py` only: the past of a chain (`_unit_chain` backwards), and `_simulate_blocks` with an optional run-in and an optional counter. Without them every figure stays the same, bit for bit. `mc_zonal.py` shares `_PocketRun` and follows in slice 2.

Readers: none in this issue. P0 removes `outage_frequency` from `NOT_YET_JUDGED` in a PR of its own; issue 03 then offers the goal.

## Slices

| PR | Content | Waits for |
|---|---|---|
| 1 | run-in, counter, both subjects, one area, steps of any length | #3111, #3136 |
| 2 | areas and pockets in `mc_zonal`, closed-form feeders, common causes, planned outages | 1 |
| 3 | range, rare outages, known effects, table of all nine templates | 2; better after 34 |

About 600 to 900 lines each with tests. Extra time: the run-in doubles the steps of a one-week run and adds 2 % to a full year.

## Tests, each with a mutant that fails it

- One unit, repair shorter than the week and 1,178.5 h: 0.0154 a year. Mutant: hour 0 counted (0.124).
- The same with a 4 h battery: 0.0153. Mutant: no run-in (0.123).
- Battery of 120 h: 0.040 a year and 1.9 h/yr. Mutant: run-in starts at half its length with a full store.
- Hours and energy of the counted week without a run-in: equal to `mc_adequacy`, bit for bit.
- Backward chain: share of time out, and correlation from hour to hour, as forwards; also with steps of 1 and 3 h in one block.
- Two units that must both be out: against the exact chain.
- A battery that empties inside a 3 h step: one interruption. An interruption across a step boundary: one.
- Sun every noon during one long outage: one interruption per night.
- Two sampled weeks in one period: nothing counted at the jump.
- Weight 52 and a full year give the same figure on constant inputs.
- Critical load cut last: no interruption while the shortfall is below the other load; beside it the upper count.
- No critical load: "does not apply", not 0.

## Templates (ALL-TEMPLATES-1)

| Template | After slice 3 |
|---|---|
| Data centre, single and staged | works; critical: `it_load` |
| Microgrid, single and staged | works; critical: `hospital_load` |
| Hydrogen, single and staged; ammonia, staged | all load and critical (`process_load`) work; the product's deliveries belong to issue 16 |
| Concentrator, staged | works; critical: `site_services` |
| Hybrid plant | does not apply: no load; interruptions of the export with issue 16, slice 5 |

## Questions to GK A2

1. **Condition 5:** may the run-in replace "an outage already running when the week starts is no event"? It gives the same answer without a battery and the right one with a battery.
2. **Hours:** the same run-in raises the certificate's hours (last column). Use it there too, as a PR of its own with before and after for all nine templates? My recommendation: yes, and in the same change for P0, since the error is on the favourable side. Until then the result shows the hours of both, never a frequency beside hours from another start without saying so.
3. **Two nights, two interruptions:** right for a goal in interruptions a year?
4. **Critical load cut last,** with the other count as the upper end: agreed?
5. **Known effects with a rate:** agreed with the list, or "not decided" until each has a published rate?
