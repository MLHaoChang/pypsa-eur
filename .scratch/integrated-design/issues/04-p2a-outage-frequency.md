<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 04 P2a: how often and how long the critical load is out

Status: plan `../p2a-plan.md` has GK A2's GO with conditions, 23 December; builder when #3111 is on master
Size: M
Review: GK A2
Blocked by: code: #3111, #3136, E4-35

**Goal:** Outages per year and outage hours of the critical load, from the drawn paths.

**Files:** `services/adequacy/outage_frequency.py` (new), small changes in `mc.py`.

## Conditions

1. An outage that spans several steps, or a week boundary, counts once.
2. Short and long interruptions apart; the boundary is a labelled setting (3 minutes, EN 50160, clause to be checked). At hourly steps the short ones are "not judged", never 0.
3. One event per outage, also when a switch fails or load stays cut (N15 and condition 23 in `../../reliability-network/issues/03-switching.md`).
4. Every index comes from the same draws.
5. **An outage already running when the counted hours start is no event.** Its hours count. The run-in of E4-35 tells the two apart (GK A2, 23 December; replaces the rule "short in the first hour is no event", which gives eight times too many with a battery, `../p2a-plan.md`). A full year that stands for itself gets the last hours of the same year before it, for the count only.
6. Until this is built, no goal by number of outages is offered (issue 03, condition 5), and a stored figure for it reads "not judged" with that reason.
7. **GK A2's conditions for the GO** (23 December):
   - Two nights within one outage are two interruptions.
   - Critical load: two counts, and the upper one decides. "Reached" only if the count with every hub shortfall reaching the critical load meets the goal too; "missed" only if the lower count misses; between them "not decided", with what would settle it: a stated order of load shedding.
   - Effects of known size: high ends for the rates, read from the shared table: load breaker 1/210 a year, false trip 1/15 per source bus, failure to clear 6 % per fault; cooling 0.016 a year, a fault that stops all chillers named as not counted.
   - Several units out together (E4-39): where too few interruptions were drawn, the upper end is at least the count without batteries, worked out exactly from failure and repair rates, hour by hour. Prove or test that a battery never adds an interruption under the dispatch rule; else "not decided" there.
   - Closed-form feeders: the sum of the repair rates holds when all parallel feeders must be out; for "2 of 3 needed" add up the pairs. Test one of each.
   - A fixed number of draws or the fixed looks of E4-27; no stop when the figure looks steady.
   - Hours of the counted run equal the certificate's bit for bit, also in slice 2 and with common causes.
   - Test at one failure in 650 years too, with few draws.
   - Several sampled weeks inside one period: checked on E4-35's code (@8d20712f), one run-in for the whole period; outages run on across the jump, so nothing is counted twice. Test it.

## Tests, each with a mutant that fails it

- One unit with known rate and repair time: frequency and hours against the formula. Once with a repair shorter than the week and once with the transformer's 1,178.5 h: 0.0154 events a year. The mutant that counts outages running at the start gives about 0.12 and fails.
- Weights of representative weeks and steps other than 1 h.

## Templates (ALL-TEMPLATES-1)

The PR carries this table with *works* (test), *does not apply* (reason) or *missing* (issue).

| Template | Expected here |
|---|---|
| Data centre | works |
| Data centre, staged | works, per period |
| Microgrid | works, hospital |
| Microgrid, staged | works, hospital, per period |
| Hybrid plant | does not apply: no critical load named |
| Hydrogen | does not apply: no critical load named |
| Hydrogen, staged | does not apply: no critical load named |
| Ammonia, staged | does not apply: no critical load named |
| Concentrator, staged | works if a critical load is named |
