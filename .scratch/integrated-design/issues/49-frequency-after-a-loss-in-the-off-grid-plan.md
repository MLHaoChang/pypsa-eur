<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 49 The off-grid plan keeps the frequency after a loss

Status: draft, waits for GK GridSpine's OK
Size: S
Review: GK GridSpine
Builder: proposed the microgrid session (7), which knows these rows; the coordinator decides
Blocked by: nothing in content; `island.py` is also changed by #3351, so merge after it

**Fault:** the plan keeps enough power for the loss of the PV, a unit or a load step, but not enough droop. The grid check then fails on the settled frequency. Microgrid, 5 new batteries, hour 110: 11.35 MW of PV lost, 11 MW per Hz of droop gain, 1.03 Hz off, limit 1 Hz. Without the row the search has to buy 6 batteries (EUR 5.84 million); with it 1 battery and 1 diesel have no failed check (2.35 million). Table: issue 47, Microgrid.

**What is there already** (`services/solver/island.py`): the droop gain `k_sum`, the limit `qss_band_hz` of the steady island, and the row for the pickup blocks (`Island-qss-block`). `_event_rows` builds the power rows for load step (E2), loss of a unit (E3) and loss of the PV (E5), without the frequency.

## Condition

1. Each event row of E2, E3 and E5 gets a second row: droop gain that remains x allowed deviation >= the step + the site's losses. For E3 the gain without the lost unit. Same scenario, same limit and same units as the check judges with (`gridspine` `frequency.campus_frequency_study`).
2. Gain of a battery that reaches its limit during the event is less than its droop says. Say in the docstring how this is covered: a margin, or a row that is exact. The measurement held PV at 97 % of the full gain and passed with 1, 3, 4 and 5 new batteries; that is no proof of the margin.
3. A genset counts only as the check counts it (online, droop governor).
4. A site that cannot hold the row says which event and by how much, as the other rows do. It doesn't become a silent skip.
5. Rows off or skipped: nothing changes, to the last digit. The staged microgrid keeps no failing hour; its cost before and after is in the PR.
6. Stored results that the row changes read out of date.

## Tests, each with a mutant that fails it

- Made-up site: battery 10 MW, droop 2 %, 50 Hz, limit 1 Hz, charging at 5 MW, PV 12 MW: the power row holds it, the frequency row limits PV to 10 MW less the losses. Mutant: the row is missing.
- Droop 4 % on the same site: 5 MW. Mutant: droop left out of the gain.
- Loss of one of two equal batteries: gain of the other only. Mutant: full gain.
- One-year microgrid with 5 new batteries and all sizes fixed: no failing hour (today 1); yearly cost within EUR 0.02 million of 3.358 million.
- The check's settled frequency and the row agree on an hour in which no battery is at its limit, within 0.01 Hz.

**Not in it:** sharing between equal batteries (2 new batteries, hours 40 and 136: one charges at full rating while the others stand at 0 and is overloaded). GK GridSpine decides whether that joins PR 0 of issue 47.
