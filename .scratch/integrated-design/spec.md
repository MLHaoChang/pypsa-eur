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
- **Back from step 5 to step 3.** A failed check becomes a limit for the search or a named remedy. It never rules out larger sets: more assets can make fault level or voltage worse. At most a stated number of rounds (issue 08, condition 12). **There is one run and one result for the user, #3351.** The sizing in rounds (`/chain-feedback`) gets no page; its translation from a failed check to a need is reused, its free sizes are not.
- **A stopped solve, simulation or load flow is never a result.**

## The rules

### Goal

- Minimised: investment (default) or lifetime cost. Equipment still worth something at the end of the study counts with its remaining years at the real rate, in prices of the last study year; the figure without any end value always stands beside it (END-VALUE-1, owner).
- Targets: any number, each with subject, index, rule, value, source. Every target holds in every period; no averages over periods (STAGE-GOAL-1, owner: every stage of a project reaches the goal, or the design does not).
- **Several goals together:** each is judged on its own figure and range, and all must be reached. The worst state is the state of the design: one "not reached" makes it not reached, else one "not decided" makes it not decided. Cost never trades one goal against another.
- **A goal for a part of the site** (the hospital, the critical load): its short hours are also short hours of the site. With the same or a looser limit in h/yr the site's goal already contains it, and the page says so. It asks for more only with a stricter limit. This holds for hours and for energy not served, not for the number of outages: one long outage of the site can hold several of the hospital.
- Defaults, all marked assumed and changeable: 3 h/yr for sites with load; 99 % of the contracted yearly amount for hydrogen, ammonia and concentrate, from own production (PRODUCT-GOAL-1); for the hybrid plant 97 % of the energy the plant would deliver with no failures (HYBRID-GOAL-1; its sources count time, not energy). That reference is the failure-free delivery of the baseline as first dimensioned, on the same weather, and stays fixed for every design. The share is delivered energy divided by that reference. A design can therefore never improve its share by lowering its own reference; a share above 100 % is possible and is shown with its MWh.
- Make-up period per product goal (LATE-DELIVERY-1): 30 days from the missed delivery by default, from real spare production. What a store delivers during an outage is a delivery in time and is never counted as missed; the 30 days are for what was really missed.
- Sustainability per campus: CO₂, renewable share, hourly matching. None set means none.

### Baseline

- Default: as first dimensioned, that is what the site has plus what it needs to serve the load when nothing fails (BASELINE-1). What that buys is its own cost line. "As it is today" and "bare site" can be chosen; the choice never changes the proposed design: the search always starts from none of the offered units, so a cheaper set is never missed because the baseline had bought something else.
- One rule for every site: if the shipped sizes serve the load when nothing fails, nothing is added. Else the least-cost plan with the shipped sizes as lower limits, listed with amount and cost.
- The project's own rules, such as the island rule, do not apply to the baseline.

### Upgrade

- Units on offer have a size, a cost per purchase year, failure data and a common-cause group, each with a source. Feeders, transformers and grid connections are units like any other.
- **Every offered set is simulated.** Pruning only above a measured limit, named in the result and tested against brute force.
- A set counts only when the dispatch solve with it is optimal and sheds no load.
- **The project's rules limit the search from the start.** Sets that break one stay on the curve, marked. The cheapest set without the rule is shown beside the answer.
- **Drawing until it is decided:** five looks of 20,000 draws, fixed beforehand; only undecided sets go on. The looks share one-sided 2.5 %, the confirmation of the chosen set on fresh draws has the other 2.5 %. The confirmation is larger than the search, about 320,000 draws. A cheaper set still undecided at the end makes the result "not settled" and is named.

### Reliability

- Scope: today's certificate, feeders to critical loads included. The energy-cap search's "met" is never the verdict.
- **Goal reached:** the whole range is within the goal, unchecked and not-judged hours included, and nothing is held back. Stored common causes or maintenance windows that were not counted hold it back.
- **No "reached" with a unit without failure data,** on every site and however small the unit (as P0's records have it): the figure reads "not decided", or "not reached" where that is certain, and the page names the unit. So no shipped template reads "reached" until issue 30 has the data. Later, as a change of its own, "reached" is allowed when the goal is still reached with every such unit always out. GK A2 (14) agrees, for hours and energy and only with at most one battery, or several with the same power, energy and efficiency (tested, not proven): with different ones it is no upper bound, because the fullest battery serves first, so the figure stays "not decided". The number of outages is not covered. For "Validated" the load flow must have judged the states with the unit out. By that test the data centre with four generators passes (0.04) and the microgrid with one diesel does not (11.7 (11.0 to 12.3) without wind and solar); two diesels and a second feeder do (1.5).
- **Machines and stores without published data get a low and a high value (ASSUMED-RANGE-1, owner, 23 December),** each end from a cited figure for a comparable class, never bare judgement; a design target may be the good end only (GK A2). The result is decided only if all bad ends together and all good ends together agree, and says "rests on assumed failure data for ...". Conditions: issue 30, point 5.
- **Hours with the grid out, electrical model there, no island data** (ISLAND-DATA-2): they raise the upper end of the range, as every state that cannot be judged. It comes from a second count per draw, in which an hour is short if it is short or the grid is out. The goal can then stay "not decided", and the page offers to enter the data. Without an electrical model at all, REL-NET-NOMODEL-1 holds: today's figure with a note, never "validated".
- Every figure is per year and per period, never the sum over the years a period stands for.
- No shortfall seen is not zero: it gets an upper value, or an exact proof (ZERO-SHORTFALL-1).
- Causes stay apart; each hour counts once, combinations on their own line.
- Outages of lines, cables and transformers happen inside the hour-by-hour simulation, battery included (`branch-outages.md`, conditions I1 to I13). Every state they lead to is judged by AC load flow: acceptable, not acceptable, not judged (`../reliability-network/issues/02`).
- Existing switches count, and so does a switch that fails (`../reliability-network/issues/03`). Shifting output between running units is shown separately. A battery relieves an overloaded branch, transformer or grid connection only where the project states an automatic control for it (BATTERY-RELIEF-1 to -3, issues 07 and 31). During planned maintenance it always counts, and where the limiting connection is not known the range spans both cases (BATTERY-RELIEF-3, owner). Otherwise it does not count there, and the figure with its help stands beside. It always counts where a part of the site has no supply from outside: missing power there, within its power and energy. What it gives by plan with nothing failed counts too.

### Compliance

- The rules follow the connection and each unit, not the site type: a demand site with its own wind has both kinds. The class is a fact with its source, and the user can change it.
- The campus study runs on the chosen design in a private folder, with the site's grid code and control strategy, both named with their fingerprint. The user's own study is not touched.
- A check passes, fails, is unknown, was not run, or does not apply (with the reason). Only passes and "does not apply" make a pass.
- A pass that rests on assumed values is a pass and says so: "Pass, on 2 assumed values", with totals such as "8 passes, 5 on assumed values" (INPUT-ASSUMED-1, owner).
- **Electrical equipment** (transformers, cables, switchgear, capacitor banks) comes from the joint optimisation. Until its result is there or once it is out of date, the simpler method's cost stands, marked "preliminary", also "incomplete" when it could not meet every need (MILP-FRESH-2, owner). A preliminary choice never leads to "Validated". What the search hands over and gets back: issue 08, condition 9.
- Capacitor banks carry no extra reserve; the operator's limits in every hour and outage decide, and the distance to the limit is shown. Transformers keep their 20 % (CAP-RESERVE-1, owner).
- **The control strategy is judged, not only named (APPLY-LOSS-1, decided under NIGHT-1 on 24 December, the owner has not confirmed it yet).** Where the loss of a transformer separates the site from the grid, a loss that fails in the island check is a failed check, and one that is not judged is an open check. Both keep the design from "Validated". The verdict comes from E8-41, field `loss`.
- The battery's reserve time on an island is the longer of the check's settling time and the gensets' start plus synchronising time, shown with what must have started by then (RESERVE-TIME-1, owner).

### Verdict

Two separate words:

- **"Reliability goal reached / not reached / not decided"** is the answer of the outage simulation.
- **"Validated"** needs all four: goal reached, load flow of the outage states done, every grid check passed, every step complete on one design. Else "Not validated", with the reasons.

**What is left out (VALIDATED-1, owner, 22 December; rules of GK A2 (12)).** Three kinds, never mixed:

| Kind | What happens | Examples |
|---|---|---|
| **Known size** | added to the bad end of the range as a line of its own, with its source; the goal is judged on that end. Separately for hours, energy and number of outages: a size for hours is no size for the others. Library values count and are marked "assumed" | breaker that fails to open, 0.015 h/yr with 19 branches; a protection that trips without a fault |
| **No size known, a limit of the method** | stands in a short list right beside the word, on every page, report and export. The list is fixed in the code, the same for every project; a run cannot add to it | words agreed by UX (67) with P0, heading "Not covered by this result:": voltage dips; wrong protection settings; operating errors; events the failure data do not include; common causes, and where the project states some, "Common causes other than the ones you entered". GK A2 (14) agrees with the entries and proposes "... other than the ones counted here", because the app will count one from its library that the user did not enter; UX decides |
| **Left out by this run** | refuses the word | a missing input or failure rate, a week or a window repeated for the year, a capped search, states not judged, a step not run, a stated common cause not counted, an overload with load behind it on a site without data on schemes and relays |

- Example, data centre with a second transformer, two generators and two shared switchgears: 0.9 (0.8 to 0.9) h/yr; a known effect of 0.1 (made-up) gives 1.0 at the bad end, within 3. (The owner saw 0.8 (0.7 to 0.9), before OUTAGE-DATA-4; the same 1.0.)
- A week that stands for the year does not refuse the word only when nothing in the model changes over the year. The code checks that on the inputs; the user cannot declare it.
- Library and assumed rates and prices do not refuse it; "assumed" stands beside the word.
- **No template gets the word as shipped.** What each one needs: issue 32.

### Run time

Up to 24 h for the whole chain (RUNTIME-24H-1), as its own job with progress, estimate, saved steps, resume and cancel. It has its own lane, one design at a time; other calculations go on beside it (DESIGN-QUEUE-1, owner). A time limit never changes a figure; it ends as "not decided". A quick estimate is labelled as one.

## Worked examples

Calculated on 22 December, without load flow or grid checks: electricity with P0's simulation (`repro/example_sets_exact.py`), hydrogen with `repro/example_h2.py`. In brackets the 95 % range. The share of a transformer or feeder that alone supplies a critical load is taken at its exact expected value, so it no longer widens the range. With a battery or generator behind it P0's code cuts the mean at 0, and the method changes (issue 01). The data centre's batteries do stand behind the transformer; its figures hold as method figures because they lie far from 0, where that cut does not act (GK A2). On the microgrid nothing stands behind the hospital feeder. Upper ends of figures below about 1 h/yr are probably too low (GK A2: few draws with a shortfall); no decision in the tables depends on them; `repro/example_sets.py` is the older script without that. Method figures, no design advice.

### Data centre, goal 3 h/yr

100,000 draws of one week (`repro/example_grid_connection.py`). Generators of 10 MW at EUR 5.8 million each (the library's 581 EUR/kW, a gas turbine's price; a gas engine is 633, ENGINE-PRICE-1, so 6.3 million: the costs below rise by 9 %, the hours stay), batteries of 5 MW and 4 hours at EUR 4.87 million (from its parts, issue 06). Two published figures carry the result, both without a spare transformer:

- **Site transformer** (OUTAGE-DATA-2): one failure in 65 years, 1,178.5 h to repair: 18.1 h/yr.
- **Grid connection** (OUTAGE-DATA-4, owner): one 110 kV breaker (one failure in 48 years, 15 h) plus one transformer as above: 18.4 h/yr, drawn as one unit with a mean repair of 509 h. The line or cable is not counted. Before it was 0.2 % and 12 h without a source: almost the same hours (17.5), but in short outages.

| Units added | Investment without the transformer | One transformer | Two transformers |
|---|---|---|---|
| none (baseline) | 0 | 36.6 (36.2 to 37.0) h/yr | 18.3 (17.9 to 18.7) |
| 1 generator | EUR 5.8 million | 20.7 (20.6 to 20.8) | **2.7 (2.6 to 2.8)** |
| 1 generator, 1 battery | EUR 10.7 million | 20.6 (20.5 to 20.7) | 2.5 (2.5 to 2.6) |
| 2 generators | EUR 11.6 million | 18.3 (18.2 to 18.4) | 0.28 (0.26 to 0.30) |
| 1 generator, 2 batteries | EUR 15.5 million | 20.1 (20.0 to 20.2) | 2.1 (2.0 to 2.1) |
| 3 generators | EUR 17.4 million | 18.1 (18.0 to 18.2) | 0.06 (0.05 to 0.06) |

By hand, two transformers: one of five generators is out 14.1 % of the time, so 0.141 x 18.4 = 2.6 for one added generator, plus 0.04 with the connection up; two of six 1.25 %, so 0.27 for two.

- **The goal needs a second transformer.** With one, its own 18.1 h/yr are more than the goal, whatever else is added. The transformer with its two bays costs about EUR 1.76 million (assumed, `cost-path.md`; today's price may be higher). It is in every set that reaches the goal, so it changes the sum, not the choice.
- **Cheapest set in this table: a second transformer and one generator,** about EUR 7.6 million, as before the new data. With switchgear and the other known effects no set reaches the goal yet (below).
- **Batteries are worth less than before:** the outage of the connection now lasts weeks, a battery four hours. Two batteries beside one generator give 2.1 instead of 1.3.
- **The outage is rare and long, so plain draws are weak:** 100,000 of them give 2.5 (2.0 to 3.0) for one generator, not decided. The table raises the rate of the connection 40 times and divides the difference by 36.97, the ratio of the unavailabilities (GK A2; dividing by 40, as before 22 December 15:40Z, gave 8 % too little); 20 times, ratio 19.23, agrees: 2.6 (2.5 to 2.7). The engine needs the two groups of issue 01, condition 5, for the grid connection too.
- **The rooftop solar has no failure data.** With it always out, four generators still give 0.04.
- **Switchgear faults are not in the table and turn the choice.** Library value 0.0036 failures a year, 83 h, assumed, so 0.30 h/yr each; simulated 0.29 and 0.60 for one and two that every supply path shares (`repro/example_switchgear.py`). Added to the table:

  | Units added, with a second transformer | Without switchgear faults | One shared (site board) | Two shared |
  |---|---|---|---|
  | 1 generator, EUR 5.8 million | 2.7 | 2.96 (2.87 to 3.04) | **3.3 (3.2 to 3.4)** |
  | 1 generator, 1 battery, EUR 10.7 million | 2.5 | 2.8 | 3.1 (3.1 to 3.2) |
  | 2 generators, EUR 11.6 million | 0.3 | 0.6 | **0.9 (0.8 to 0.9)** |
  | 1 generator, 2 batteries, EUR 15.5 million | 2.1 | 2.3 | 2.7 (2.6 to 2.7) |

  **First slice (issue 01, condition 9; replaces this table for the answer):** every connection of both boards and the three breakers that alone feed a load, on the upper end: one generator up to 5.2, "not decided"; two generators up to 2.8, of which 2.5 are assumed switchgear faults. **With the other effects of known size it is not decided:** protection that trips without a fault 0.1, breaker that fails to open 0.015, cooling 0.2 (table "Simplifications") bring two generators to 3.2 and three to 3.03. These use the source's average, one board fault in 890 years. **The range takes the bad end of every line** (GK A2, 23 December; issue 01, condition 12): 5.48 with two generators, 5.38 with three, 5.51 with four. So **no number of generators reaches the goal**. The site's board in two sections with a coupler, with cooling and offices fed from both, brings two generators to 3.33 (issue 37, built next: BOARD-SPLIT-1, owner), still not decided; with the IT board in two sections as well 2.11 (P0's code, not checked by GK A2, failed starts not in it). The table counts one breaker per switchgear, as an example. With two shared switchgears, two generators are the cheapest set that reaches the goal; one generator misses it, with or without one battery. With one shared switchgear, one generator lies right at the goal and is not decided. More units lower none of the switchgears' share. The example counts one breaker per switchgear. A board has several: with four breakers whose fault takes out the whole board, that board alone adds about 1.2 h/yr (4 x 0.30, calculated). The number comes from the campus file (issue 07, condition 4).
- **The battery at the grid connection (BATTERY-RELIEF-2) changed nothing here** with the old data (`repro/example_battery_held.py`): a shortfall with the connection up needs at least four of the five generators out. Not run again.
- **The two transformers are drawn independently.** One event that takes both is not counted and is named.
- **The project's island rule** asks for at least 4 such generators if generators alone meet it (P0's finding): EUR 23.3 million plus the transformer. With two transformers that set has 0.04 (0.04 to 0.05) h/yr, and 0.6 (0.5 to 0.7) with two shared switchgears (20,000 draws, no load flow). The page shows that answer first and the cheaper set beside it.

### Microgrid, goal 3 h/yr

100,000 draws, 2 diesels 20,000 (*). Hospital feeder from published data, 1 km of cable (length assumed): one failure in 48.6 years, 94.6 h to repair, 1.95 h/yr. All load, hospital included:

| Units added | Investment without the feeder | One feeder | Two feeders |
|---|---|---|---|
| none (baseline) | 0 | 7.4 (7.1 to 7.8) h/yr | 5.5 (5.2 to 5.8) |
| 1 diesel of 3 MW | EUR 1.4 million | **2.3 (2.2 to 2.4)** | 0.3 (0.2 to 0.4) |
| 1 battery of 3 MW, 4 h | EUR 2.9 million | 3.2 (3.0 to 3.4) | 1.3 (1.1 to 1.4) |
| 2 diesels * | EUR 2.8 million | 2.0 (1.9 to 2.4) | 0.03 (0.00 to 0.07) |

- **One diesel reaches the goal, for the site and for the hospital, if solar, wind, fuel store and switchgear never fail.** They have no failure data yet, so the page says "not decided": the hospital's hours are part of the site's 2.3. No second feeder is needed.
- **The diesels share one fuel store, which is not in the table.** Drawn as a common cause with the library's value (0.05 failures a year, 24 h, judgement), it adds 0.46 h/yr (`repro/example_fuel_store.py`, 100,000 draws or more); solar, wind and battery carry the rest of its 1.2 hours:

  | Units added | Feeders | Without the fuel store's failure | With it |
  |---|---|---|---|
  | none (baseline) | one | 7.4 | 7.9 (7.6 to 8.2) |
  | 1 diesel | one | 2.3 | **2.7 (2.7 to 2.8)** |
  | 1 battery | one | 3.2 | 3.5 (3.3 to 3.7) |
  | 2 diesels | one | 2.0 | 2.4 (2.4 to 2.5) |
  | 1 diesel | two | 0.3 | 0.8 (0.7 to 0.9) |
  | none | two | 5.5 | 5.9 (5.6 to 6.3) |
  | 1 battery | two | 1.3 | 1.6 (1.4 to 1.7) |
  | 2 diesels | two | 0.03 | 0.5 (0.5 to 0.5) |

  One diesel still reaches the goal when the store is drawn. With the upper bound of 1.2 h/yr instead it reads "not decided" (2.3 + 1.2 = 3.5), so the microgrid slice draws it. The room left is small. Switchgear faults have a known size and go on the upper end as their own line (GK A2; issue 01, condition 9). One diesel (up to 5.3) and two diesels (up to 5.1) then read "not decided". One diesel with a second feeder comes to 2.95, of which 2.0 are assumed switchgear faults, and to 3.06 with protection (0.1) and a breaker that fails to open (0.006): **not decided** as well. With every line at its bad end (issue 01, condition 12) it is 4.76, and 4.49 with a second diesel, if every diesel starts; with start failures at their bad end one diesel is 5.93. The main board in two sections, homes fed from both, and the hospital's board in two as well still gives 4.2, with diesels out 5 % of the time and failing together at the bad end (issue 37, GK A2). **Published records reach from 0.2 to 12.3 % out of service. At that end no design offered today reaches 3 h/yr; three existing diesels plus three of another kind with their own fuel store come to 0.9, if the two kinds share no cause of failure; plus two to 2.3 to 2.5, too little room (issue 38, checked by GK A2).** A result that stays open for this reason names it and says which figure of the site's own records would settle it. Batteries start every week full here; P0's run over 52 weeks in a row found no effect on this site.
- **Two goals.** The default is 3 h/yr for both, so the hospital's goal asks for nothing more. With 1 h/yr for the hospital, an example and no default, the single feeder's 1.95 h/yr are already too much: the site then needs the second feeder beside the diesel. With both, the whole site has 0.3 h/yr, so the hospital has no more than that.
- **That rests on the assumed length.** At 2 km the feeder alone gives 3.9 h/yr, and only a second feeder helps. The page shows the length beside the result.

### Hydrogen hub, goal 99 % delivered

P11's prototype with two faults corrected (below), least-cost plan, 60 years of draws. Run again on 23 December on master d4230c35 with the real rate of 4.90 % (REAL-RATE-1): the same shares as at 7 %, though the plan now buys 61 MW of solar, 20 MW of wind and a battery of about 9.5 MW instead of 54 MW of solar alone. The prototype lets neither wind nor solar fail:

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
| Three or more branches with an outage in the same year are drawn as one group, not each combination | each combination by itself | time | counted as whole lost years they would add 2.2 h/yr at the upper end with 19 branches (GK A2), so they are drawn | share covered |
| An overload costs only the smallest load cut | without an automatic scheme that sheds load before the relay trips, the remaining branch trips too and everything behind it is lost | missing data on schemes and relays | not measured; figures too good on a site without one. At 167 % load a relay can trip within 2 to 7 s (GK GridSpine, calculated with assumed settings) | named |
| A breaker that fails to open is not counted | a state per breaker | time | about 0.015 h/yr with 19 branches (calculated from assumed library values, issue 07) | named, added to the bad end |
| Standby generators always start | failure to start on demand | not built yet, issue 05 adds it | not measured; figures too good | named |
| Stores start every modelled week full | weeks in sequence, or a run-in | not built yet, issue 05 adds it | not measured; figures too good | named |
| One week, repeated | a year of weather | missing data in the week-based templates | not measured | hours covered, scaled to a year |
| Wind, solar, synthesis, crushers and mills do not fail | failure data per unit | missing data | not measured; figures too good | named per unit |
| Outages are independent unless a common cause is entered | shared causes from data | missing data | figures too good | named |
| Library failure rates and repair times | the site's own | missing data | decides the result on some sites, see above | marked assumed or library, editable |
| Transformers, cables, switchgear and UPS keep today's price | falling or rising price | missing data | not measured | marked assumed |
| A protection that trips without a fault is not counted | a state per protection | not built yet | library: 0.05 a year, 2 h, so 0.1 h/yr per source bus, both judgement; bad end 1/15 a year x 4 h, 0.27 | named, added to the bad end |
| A shared on-site fuel store is not counted | a common cause of the generators that run from it, drawn in the simulation (issue 05) | not built yet; library: 0.05 a year, 24 h, judgement | microgrid: drawn it adds 0.46 h/yr (example above); as an upper bound 1.2 h/yr, those hours x the largest load for energy, 0.05 outages a year | added to the bad end until it is drawn; "assumed" beside it |
| Cooling and plant controls are not counted | units of their own | not built yet; library values, judgement | cooling, two of three out: 0.2 h/yr (calculated), also as bad end; one fault that stops all chillers: no published figure, named as not counted; a pair of controllers about 0 | added to the bad end where the site has them; "assumed" beside it |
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

Order, and what each package waits for: `order.md`.

`issues/01` to `22`, one per package; 23 to 28 are faults in today's grid checks, found on the way, to be fixed before P7; 29 is the conversion of money years, 30 the missing failure data, 31 the battery at the grid connection, 32 what stands between each template and "Validated", 34 the rare outages drawn as groups, 35 the infrequent limit for motor starts (file comes with PR #3117), 36 the EU minimum efficiency beside a chosen transformer (file comes with PR #3127), 37 the switchboard in two sections as a unit on offer, 33 the certificate that is silent on the fuel store. The network's are `../reliability-network/issues/02` (P3) and `03` (P3b). Every issue has the table of templates. A package that works only on the data centre is not done.

## Open

- Failure data for wind, solar, synthesis, crushers and mills: low and high values are found (`.scratch/assumed-ranges/template-table.md` on `claude/assumed-range-templates`), not yet in a template. They count for a product goal only once issue 16 simulates the machines; the ammonia tank has no high value (issue 30).
- Both worked examples stay "not decided" until a board in two sections is on offer and simulated (issue 37, next after P0's PR 2).
- The other assumed lines (load breaker, cooling, protection) have no bad end yet (issue 30, point 7).
- A full year of load and weather in eight templates (issue 32).
- The grid connection's value is decided (OUTAGE-DATA-4: 18.4 h/yr); its PR brings it into seven templates. The line or cable is not counted.
- Prices of transformers above 40 MVA.
