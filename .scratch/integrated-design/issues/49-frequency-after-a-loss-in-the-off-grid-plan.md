<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 49 The off-grid plan keeps the frequency after a loss

Status: being built since 30 December; GO from GK GridSpine (29 December, on 3e5283bb61), with an exact row; its conditions are in the text
Size: S to M
Review: GK GridSpine
Builder: the microgrid session (7), decided by the coordinator on 29 December; after its MG-REPAIR-1 PR
Blocked by: nothing (#3351, #3493 and #3290 are on master)

**Fault:** the plan keeps enough power for the loss of the PV, a unit or a load step, but not enough droop. The grid check then fails on the settled frequency. Microgrid, 5 new batteries, hour 110: 11.35 MW of PV lost, 11 MW per Hz of droop gain, 1.03 Hz off, limit 1 Hz. Without the row the search has to buy 6 batteries (EUR 5.84 million); with it 1 battery and 1 diesel have no failed check (2.35 million). Table: issue 47, Microgrid.

**What is there already** (`services/solver/island.py`): the droop gain `k_sum`, the limit `qss_band_hz` of the steady island, and the row for the pickup blocks (`Island-qss-block`). `_event_rows` builds the power rows for load step (E2), loss of a unit (E3) and loss of the PV (E5), without the frequency.

## Conditions

1. **Exact row, no margin.** A unit gives the smaller of its headroom and gain x deviation. Per grid-forming battery and hour a variable c with c <= headroom and c <= K x B; the row: sum of c >= step + the site's losses. A larger c only helps, so c settles at the minimum, as `Island-genset-credit` does. The check's `_settled_hz` works the same way.
2. **It replaces the power row of the same event,** which it implies. One c per unit, hour and direction serves E2, E3 and E5; E3 leaves out the lost unit's c.
3. **B, the allowed deviation:** upward min(`qss_band_hz`, f0 - `f_min_hz`), downward min(`qss_band_hz`, `f_max_hz` - f0), from the steady island's limits. A limit stated with two values isn't judged by the check: the row invents none, and the facts say so.
4. **Both directions:** the loss of a charging battery (`Island-n1-down`) too.
   **Loss of the grid (E1):** its settled row counts the full gain of a battery near its limit. Same c there, in this PR.
   **Gensets:** with a droop governor c is also limited by K x B, on top of today's credit; an isochronous one keeps today's credit; not running, no c.
   A site that can't hold the row says which event and by how much, as the other rows do. No silent skip.
5. Rows off or skipped: nothing changes, to the last digit. The staged microgrid keeps no failing hour; its cost before and after is in the PR.
6. Bought sizes change: stored results of projects with these rows read out of date, and the frequency cuts found for them count as old.

## Tests, each with a mutant that fails it

- Made-up site: battery 10 MW, droop 2 %, 50 Hz, limit 1 Hz, charging at 5 MW, PV 12 MW: the power row holds it, the frequency row limits PV to 10 MW less the losses. Mutant: the row is missing.
- Two batteries of 10 MW, droop 2 %, band 1 Hz, one discharging at 8 MW, one charging at 8 MW: they give 2 + 10 = 12 MW, so a loss of 12 MW less the site's losses is allowed. Mutants: sum of the headrooms (20 MW); sum of the gains (20 MW).
- Droop 4 % on the same site: 5 MW. Mutant: droop left out of the gain.
- Loss of one of two equal batteries: gain of the other only. Mutant: full gain.
- One-year microgrid with 5 new batteries and all sizes fixed: no failing hour (1 before); yearly cost at most EUR 0.02 million above the same run without the row. **Measure the run without the row first, on today's master:** the 1 hour and the 3.358 million come from HiGHS 1.14.0, before #3290; master has 1.16.1.
- The check's settled frequency and the row agree on an hour in which no battery is at its limit, within 0.01 Hz. The same in an hour with a battery at its limit.

**Not in it:** sharing between equal batteries: PR 0 of issue 47.
