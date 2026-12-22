<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 04 P2a: how often and how long the critical load is out

Status: needs-info; waits for the E4 fixes
Size: M
Review: GK A2
Blocked by: E4-01 to E4-04

**Goal:** Outages per year and outage hours of the critical load, from the drawn paths.

**Files:** `services/adequacy/outage_frequency.py` (new), small changes in `mc.py`.

## Conditions

1. An outage that spans several steps, or a week boundary, counts once.
2. Short and long interruptions apart; the boundary is a labelled setting (3 minutes, EN 50160, clause to be checked). At hourly steps the short ones are "not judged", never 0.
3. One event per outage, also when a switch fails or load stays cut (N15 and condition 23 in `../../reliability-network/issues/03-switching.md`).
4. Every index comes from the same draws.
5. An outage already under way at the start of a week gives hours but no event: draw one lead-in step (GK A2, V9).

## Tests, each with a mutant that fails it

- One unit with known rate and repair time: frequency and hours against the formula.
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
