<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Issue 04 (P2a): how often the load is interrupted, plan

23 December 2026, by the planning lead, for GK A2. Read against #3136 @17b67e41 (`services/adequacy/mc.py`, `rare_outages.py`, `critical_feeders.py`). No code yet. **GO with conditions (GK A2, 23 December): issue 04, condition 7; they outrank this text.** **Measured** = `repro/outage_frequency.py`, throwaway.

## In short

1. **An interruption is a change from supplied to short.** Counted per year and period, on the same draws as hours and energy.
2. **The ruling in condition 5 is not enough once there is a battery.** Leaving out what is short in the week's first hour works without one. With one, the week starts with a full battery while the outage is already running; the battery runs empty a few hours later and that looks like a new interruption. Measured: eight times too many.
3. **A run-in cures both.** The hours before the week are simulated too, from the same outage paths continued backwards, and nothing in them is counted. It is built in E4-35, not here; issue 04 counts on it.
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

**The run-in** comes from E4-35 (#3277, `run_up.py` on `claude/storage-carry` @77400708, read on 23 December; open, follows #3270 and #3190). Repeats of the same hours stand before the counted ones with weight 0; every chain is drawn backwards from its state in the first counted hour, so the counted outages stay the same bit for bit. Its length follows from the longest repair and the stores, at most a year. Its builder reports 21.80 ± 0.39, 14.32 ± 0.32 and 1.93 ± 0.12 h/yr for 0.5 failures a year with 4, 24 and 120 h of battery, against 22.00, 14.44 and 1.91 by formula.

What issue 04 adds:

- **A run-in also without a store.** The hours need none there, the count does: at least the step before the first counted one (`run_up.extend(inputs, 1)`).
- **A period that stands for itself** (a full year, or any whose weights equal its own hours: `run_up.repeated`) has no run-in in E4-35, and `extend` leaves it as it is. Here its own last hours stand before it, as long as the rule of E4-35 asks. Without them an outage already running would count as new: too many by about repair time / 8,760, so 13 % at 1,178.5 h.
- **Maintenance windows:** E4-35 keeps several copies of the hours (`run_up.copies`), each with its share. The count is mixed with the same shares.
- **Several sampled weeks in one period** (new in #3277): each week (`MCInputs.stretches`) now has a run-in and a starting level of its own, drawn backwards from its own first counted hour. So the step before a week's first one belongs to the same week, and an outage already running there is no event. No interruption is added or hidden at a seam between seasons any more. By reading the code, not measured: a test covers it.
- **What the counter adds itself:** #3277 has no memory of whether the step before was short. The counter keeps it through the run-in and starts it afresh at the beginning of each run-in.

**Counting.** A step that is short after one that was not is one interruption. It counts as often as its step stands in the year: `weight / step length`. On steps that are not one hour, `_follow_step` finds the changes inside the step, so a battery that runs empty within a step counts too.

**One interruption or two?** An outage that lasts through two nights with sun between them interrupts the load twice, and counts twice. "One outage is one event" (network issue 03) means: one unbroken interruption is never split because a switch, a store or a step boundary lies in it.

**Which load.**

| Subject | Short when |
|---|---|
| All load | the hub or any separated pocket is short (the union, as the hours) |
| Critical load | its own pocket is short, or the hub's shortfall is larger than the load there that is not critical. That critical load is cut last is an assumption, named. Beside it the count if every shortfall of the hub reached it; that one decides |

Without a load named critical: "does not apply", with the reason.

**Closed-form feeders** (`compose`, pockets that are not simulated): interruptions a year = product of the feeders' unavailabilities x the sum of 1 / repair time x 8,760, only in hours with load. Added to the count, without taking off the overlap: on the safe side, named.

**The range.** Counts are few and their weights differ, so the gamma interval for weighted sums of issue 01, condition 5, not the normal one. Fewer than 10 draws with an interruption: no estimate alone, only with the upper end. A unit drawn too rarely (`rare_outages`): its chance x the upper end of the count in a run where its outage is certain. With issue 34's groups, the same groups.

**Short and long.** Steps of one hour cannot show an interruption of minutes. All counted ones are "long"; the short ones read "not judged", never 0. The boundary is a setting, 3 minutes, EN 50160; the builder looks up the clause. Voltage dips and switching times come with the network issues 02 and 03.

**Effects of known size** (issue 01, conditions 9 and 12) have a rate as well as hours. Upper end only: number of connections x (1/650 + 1/1,000) a year, 1/210 per breaker that alone feeds a load, 1/15 per source bus for a false trip, the sum of branch rates x 0.06 for a fault that is not cleared. For cooling: 3 pairs of 3 units, about 0.016 a year, calculated with 1 failure a year and 24 h each. Named as assumed.

## Interface

`services/adequacy/outage_frequency.py`, no template name:

```python
def interruptions(inputs, *, draws, seed, critical=None, run_in_h=None, stop_event=None) -> dict
# per subject and period: per_year, range, hours_per_year of the same run, draws with one, notes
```

In `mc.py` only an optional counter in the dispatch loop of E4-35 (`mc._run_blocks`), which reads whether the step before was short and skips the uncounted steps. Without it every figure stays the same, bit for bit. `mc_zonal.py` shares `_PocketRun` and follows in slice 2.

Readers: none in this issue. P0 removes `outage_frequency` from `NOT_YET_JUDGED` in a PR of its own; issue 03 then offers the goal.

## Slices

| PR | Content | Waits for |
|---|---|---|
| 1 | counter, run-in without stores and for a full year, both subjects, one area, steps of any length | #3111, #3136, E4-35 |
| 2 | areas and pockets in `mc_zonal`, closed-form feeders, common causes, planned outages | 1 |
| 3 | range, rare outages, known effects, table of all nine templates | 2; better after 34 |

At most 600 to 900 lines each with tests; the first is smaller now that the run-in comes from E4-35.

## Tests, each with a mutant that fails it

- One unit, repair shorter than the week and 1,178.5 h: 0.0154 a year. Mutant: hour 0 counted (0.124).
- The same with a 4 h battery: 0.0153. Mutant: no run-in (0.123).
- Battery of 120 h: 0.040 a year and 1.9 h/yr. Mutant: run-in of one day.
- Hours and energy of the counted run: equal to `mc_adequacy` with the same run-in, bit for bit.
- A full year that stands for itself, 1,178.5 h repair and a 4 h battery: 0.0153. Mutant: no hours before it (about 0.017).
- Two units that must both be out: against the exact chain.
- A battery that empties inside a 3 h step: one interruption. An interruption across a step boundary: one.
- Sun every noon during one long outage: one interruption per night.
- Two sampled weeks in one period: an outage across the jump is one interruption, and the figure is the formula's.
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

## Questions to GK A2, answered on 23 December

1. Run-in instead of the old condition 5: yes.
2. Last hours of the same year before a full year, for the count only: yes.
3. Two nights, two interruptions: yes.
4. Critical load cut last, with the other count beside it: yes, and the upper count decides.
5. Rates for the known effects: yes, with their high ends.
