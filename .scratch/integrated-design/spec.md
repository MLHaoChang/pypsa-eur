<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Integrated design: from a goal to one validated design

Spec, 22 December 2026, master 05ac647b. The owner's concept: INTEGRATED-DESIGN-1, RELIABILITY-OPT-1, INTEGRATED-GOAL-1, GOAL-COST-CO2-1. The split is approved (`packages.md`). The network part keeps its own files in `../reliability-network/`; where this spec and those differ, this one holds.

## What the user gets

The user sets a goal, for example "lowest investment with at most 3 hours of shortfall a year". The app answers on one page:

1. how reliable the site is without upgrades,
2. the cheapest units that reach the goal within all limits, and what they cost,
3. whether exactly that design passes the grid checks with its control strategy,
4. one verdict, with everything that was assumed or left out.

It works the same way for every site type, in Guided and Expert, single and staged.

## The run

| Step | Engine | Passes on | Stops the run when |
|---|---|---|---|
| **1. Goal** | goal record, study basis | targets, what is minimised, limits | a target has no meaning for this site |
| **2. Baseline** | dispatch solve, outage simulation | sizes as first dimensioned, shortfall by cause | the load cannot be served even with nothing failed |
| **3. Upgrade** | outage simulation of every offered set | chosen set, curve | - (no set reaches the goal: the closest one goes on) |
| **4. Network in outages** | load flow of the outage states, from the cheapest set upwards | final reliability figure of the chosen set | - (no electrical model: the figure stays, never "validated") |
| **5. Compliance** | campus study with the control strategy | checks, limits for step 3 | - (a failed check is a result) |
| **6. Result** | - | one record, one page, one report | - |

- **One design.** Every row of the result carries an id made from the site's inputs and its own units. Compliance names the id of the chosen row. A changed input marks the result out of date.
- **One simulation for all sets.** Every offered unit gets its own outage history once, under its own name. A set uses its part of it, so differences between sets come from the units.
- **Back from step 5 to step 3.** A failed check becomes a limit for the search or a named remedy. It never rules out larger sets: more assets can make fault level or voltage worse. The loop is `feedback.run_feedback`, at most a stated number of rounds.
- **A stopped solve, simulation or load flow is never a result.**

## The rules

### Goal

- Minimised: investment (default) or lifetime cost.
- Targets: any number, each with subject, index, rule, value, source. Every target holds in every period; no averages over periods.
- Defaults, all marked assumed and changeable: 3 h/yr for sites with load; 99 % of the contracted yearly amount for hydrogen, ammonia and concentrate, from own production (PRODUCT-GOAL-1); 97 % of the failure-free delivery for the hybrid plant (its sources count time, not energy).
- Make-up period per product goal (LATE-DELIVERY-1): 30 days from the missed delivery by default, from real spare production.
- Sustainability per campus: CO₂, renewable share, hourly matching. None set means none.

### Baseline

- Default: as first dimensioned, that is what the site has plus what it needs to serve the load when nothing fails (BASELINE-1). What that buys is its own cost line. "As it is today" and "bare site" can be chosen; the choice never changes the proposed design.
- One rule for every site: if the shipped sizes serve the load when nothing fails, nothing is added. Else the least-cost plan with the shipped sizes as lower limits, listed with amount and cost.
- The project's own rules, such as the island rule, do not apply to the baseline.

### Upgrade

- Units on offer have a size, a cost per purchase year, failure data and a common-cause group, each with a source. Feeders, transformers and grid connections are units like any other.
- **Every offered set is simulated.** Pruning only above a measured limit, named in the result and tested against brute force.
- A set counts only when the dispatch solve with it is optimal and sheds no load.
- **The project's rules limit the search from the start.** Sets that break one stay on the curve, marked. The cheapest set without the rule is shown beside the answer.
- **Drawing until it is decided:** the number of looks is fixed beforehand and they share the 5 %. The chosen set is confirmed on fresh draws. A cheaper set still undecided at the end makes the result "not settled" and is named.

### Reliability

- Scope: today's certificate, feeders to critical loads included. The energy-cap search's "met" is never the verdict.
- **Goal reached:** the whole range is within the goal, unchecked and not-judged hours included, and nothing is held back. Stored common causes or maintenance windows that were not counted hold it back.
- **No verdict while the main producers have no failure data:** wind and solar on the hybrid plant, crushers and mills for concentrate. The result says "not decided" and names them.
- Every figure is per year and per period, never the sum over the years a period stands for.
- No shortfall seen is not zero: it gets an upper value, or an exact proof (ZERO-SHORTFALL-1).
- Causes stay apart; each hour counts once, combinations on their own line.
- Outages of lines, cables and transformers happen inside the hour-by-hour simulation, battery included (`branch-outages.md`, conditions I1 to I13). Every state they lead to is judged by AC load flow: acceptable, not acceptable, not judged (`../reliability-network/issues/02`).
- Existing switches count, and so does a switch that fails (`../reliability-network/issues/03`). Shifting output between running units is shown separately.

### Compliance

- The rules follow the connection and each unit, not the site type: a demand site with its own wind has both kinds. The class is a fact with its source, and the user can change it.
- The campus study runs on the chosen design in a private folder, with the site's grid code and control strategy, both named with their fingerprint. The user's own study is not touched.
- A check passes, fails, is unknown, was not run, or does not apply (with the reason). Only passes and "does not apply" make a pass.

### Verdict

Two separate words:

- **"Reliability goal reached / not reached / not decided"** is the answer of the outage simulation.
- **"Validated"** needs all four: goal reached, load flow of the outage states done, every grid check passed, every step complete on one design. Else "Not validated", with the reasons.

### Run time

Up to 24 h for the whole chain (RUNTIME-24H-1), as its own job with progress, estimate, saved steps, resume and cancel. A time limit never changes a figure; it ends as "not decided". A quick estimate is labelled as one.

## Worked examples

Calculated on 22 December with today's engines (`repro/example_sets.py`, `repro/example_h2.py`), without load flow or grid checks. Method figures, no design advice.

### Data centre, goal 3 h/yr

**May change:** a size-matched source gives 18.1 h/yr for one transformer without a spare, 2.95 with one, against 2.1 here (`state.md`; the owner chooses). At 18.1 no set with one transformer reaches the goal. Run the table again once the value is on master, the microgrid's hospital too.

20,000 draws of one week. Generators of 10 MW at EUR 5.8 million each, batteries of 5 MW. Transformer with the library value: 0.0062 failures a year (sourced), 336 h repair (assumed).

| Units added | Investment | One transformer | Two transformers |
|---|---|---|---|
| none (baseline) | 0 | 20.9 ± 2.7 h/yr | 18.5 ± 2.0 |
| 1 generator | EUR 5.8 million | 5.3 ± 1.8 | 3.0 ± 0.7 |
| 1 generator, 2 batteries | EUR 5.8 million + batteries | 4.0 ± 1.8 | 1.6 ± 0.5 |
| 2 generators | EUR 11.6 million | 2.5 ± 1.7 | 0.2 ± 0.1 |
| 3 generators | EUR 17.4 million | 2.4 ± 1.7 | no shortfall seen |

- **With one transformer nothing is decided:** its own share is 2.1 h/yr, and the draws leave ± 1.7. About 20 times as many draws bring that to ± 0.4.
- **With a second transformer,** two generators reach the goal, and so does one generator with two batteries. Which is cheaper depends on the transformer's price and the battery's investment cost, both still missing.
- **The project's island rule** asks for at least 4 such generators if generators alone meet it (P0's finding): EUR 23.3 million. The page shows that answer first and the cheaper set beside it.

### Microgrid, goal 3 h/yr

| Units added | All load | Hospital |
|---|---|---|
| none (baseline) | 5.0 ± 0.7 h/yr | 87.6 h/yr and more, one feeder |
| 1 battery of 3 MW | 1.2 ± 0.3 | the same |
| 1 diesel of 3 MW (EUR 1.4 million) | 0.3 ± 0.1 | the same |

The site's load reaches the goal with one unit. The hospital does not with any number of them: only a second feeder helps. Two independent feeders would leave 0.9 h/yr (calculated, 0.01 x 0.01 x 8,760). The feeder's figure has no source and is being replaced.

### Hydrogen hub, goal 99 % delivered

P11's prototype with two faults corrected (below), least-cost plan, 60 years of draws:

| Units | Delivered |
|---|---|
| baseline, one electrolyser of 60 MW | 99.4 ± 0.2 %, worst year 97.3 % |
| store twice as large | 99.9 ± 0.1 %, worst year 98.4 % |
| four electrolysers of 15 MW instead of one of 60 | no loss seen |
| second grid connection | 99.4 ± 0.2 %, the same in every draw |

- **The baseline reaches the goal by these draws; nothing needs to be added.** With the first 25 years only it was 99.1 ± 0.4 % and not decided.
- Unit size matters: today an electrolyser of any size counts as one machine.
- **What the first version got wrong** (98.7 %, goal missed, and a second connection that looked worse): product was lost while the store still held some, outages were rounded up to full hours at both ends, and all units shared one random stream. Found by the second pass and GK A2. All three are conditions of issue 16.
- Still left out: minimum load and start-up of the process units.

## Simplifications

ACCURACY-FIRST-1: only for missing data or a run time above the limit. Each one is a line in the result.

| Simplification | Full model | Reason | Effect | What the user sees |
|---|---|---|---|---|
| Load flow of outage states only from the cheapest set upwards until one passes | for every set | time: about 3 h (connected) to 15 h (island) on one core per design and period, calculated | adds shortfall to the other sets; not known | curve points say "without load flow" |
| Three or more branches out at once are not dispatched | drawn too | time | counted at the upper end | share covered |
| One week, repeated | a year of weather | missing data in the week-based templates | not measured | hours covered, scaled to a year |
| Wind, solar, synthesis, crushers and mills do not fail | failure data per unit | missing data | not measured; figures too good | named per unit |
| Outages are independent unless a common cause is entered | shared causes from data | missing data | figures too good | named |
| Library failure rates and repair times | the site's own | missing data | decides the result on some sites, see above | marked assumed or library, editable |
| Transformers, cables, switchgear and UPS keep today's price | falling or rising price | missing data | not measured | marked assumed |
| Voltage dips during the fault are not counted | time simulation per fault | missing data on ride-through | not measured | named |

Not simplifications but owner decisions: re-dispatch shown separately, library rates count, a state that cannot be judged raises the upper end.

**The first slice (P0) leaves out more,** and lists it: load flow of outage states, common causes, maintenance windows, purchase years.

## Tests that carry the whole

1. Search against brute force on every template with a goal.
2. Ranges are wrong in at most 5 % of 300 seeds, on a fleet with a known answer.
3. Branch outages against the exact chain: two generators, two batteries, three branches. RBTS with sourced data (P12).
4. The same design twice, once with an asset that changes nothing, ties.
5. Changing any single input marks the result out of date.
6. A result that contradicts itself cannot be built or read.
7. Every template runs the chain or names what is missing.

## Issues

`issues/01` to `22`, one per package; 23 to 26 are faults in today's grid checks, found on the way, to be fixed before P7. The network's are `../reliability-network/issues/02` (P3) and `03` (P3b). Every issue has the table of templates. A package that works only on the data centre is not done.

## Open

- Hybrid plant: 97 % is a proposal, not an owner decision.
- Projects without island data: what do their grid-out hours count as? Two readings, see issue 07. Goes to the owner before P4.
- Busbar and switchgear faults, a breaker that fails to open, planned branch outages: a state or a named line each (issue 07).
- Prices of transformers above 40 MVA.
