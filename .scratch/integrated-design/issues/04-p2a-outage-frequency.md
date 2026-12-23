<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 04 P2a: how often and how long the critical load is out

Status: plan `../p2a-plan.md` with GK A2 (14) since 23 December; no builder yet
Size: M
Review: GK A2
Blocked by: code: #3111, #3136

**Goal:** Outages per year and outage hours of the critical load, from the drawn paths.

**Files:** `services/adequacy/outage_frequency.py` (new), small changes in `mc.py`.

## Conditions

1. An outage that spans several steps, or a week boundary, counts once.
2. Short and long interruptions apart; the boundary is a labelled setting (3 minutes, EN 50160, clause to be checked). At hourly steps the short ones are "not judged", never 0.
3. One event per outage, also when a switch fails or load stays cut (N15 and condition 23 in `../../reliability-network/issues/03-switching.md`).
4. Every index comes from the same draws.
5. **An outage already running when a modelled week starts is no event** (GK A2's ruling, 22 December). Its hours count. Each week starts from the long-run share of time in outage, so the hours are right and a count of all outages seen is not. Either draw one step before the week, so that an outage beginning in the first hour is told apart from one already running (V9), or take the frequency from the rates. Example, data centre transformer, one failure in 65 years, 1,178.5 h to repair: 18.1 h/yr; 0.108 weeks a year begin with it out against 0.0154 real failures, so counting them is about seven times too high (1,178.5 / 168). **With a battery this rule alone fails** (measured, `../p2a-plan.md`): the week starts with a full battery, which runs empty during an outage already running, and that looks like a new one, eight times too many. The plan proposes a run-in instead.
6. Until this is built, no goal by number of outages is offered (issue 03, condition 5), and a stored figure for it reads "not judged" with that reason.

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
