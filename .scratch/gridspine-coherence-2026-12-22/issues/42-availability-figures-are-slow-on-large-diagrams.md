<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 42 The failure table's availability figures take minutes on a large diagram

Status: ready-for-agent
Size: M
Review: GK A, plan first
Source: measured for issue 38, 2026-12-29 (`../cut-orders/avail.py`, 4 cores). GK A2 (14) asked for a separate issue.

## What

`fmeca_rows` calculates the whole diagram's availability twice for every element (`improvement_potential`), each time once per combination of common-cause groups (2 to the power of the number of groups). A block that counts capacity also keeps one entry for every different sum of its units' sizes (`rbd._at_least`).

| Diagram | Whole table, without the cut-set search |
|---|---|
| Every template | under 0.01 s |
| 58-of-60 equal units | 0.1 s |
| 298-of-300 equal units | 12 s |
| 16 units, all of different size | 1.1 to 1.4 s |
| 20 units, all of different size | 13 to 15 s |
| 300 units in 4 sizes | not done after 60 s |

A plan built in stages repeats this for every period.

`GET /results/fmeca` does all of it under the project's network lock (`routers/results.py`, `_fmeca_payload`). Meanwhile the FMEA tab shows its grey loading lines with no progress, and edits and other reads of the project wait or answer `network_busy`.

## Acceptance

- [ ] The figures stay exact: no cap and no sampling.
- [ ] The plan goes to GK with measured time and memory for the cases above, with and without groups, before any code. It says what happens to units that all differ in size, where the number of different sums can double with each unit.
- [ ] The base availability is calculated once per table, not once per element.
- [ ] Either the calculation no longer holds the lock, or it is short enough not to matter; the plan says which.
- [ ] Payloads of the templates stay equal to master's.

## Files

`pypsa-gui/backend/services/adequacy/fmeca.py` (`improvement_potential`, `fmeca_table`), `pypsa-gui/backend/services/adequacy/rbd.py` (`_at_least`), `pypsa-gui/backend/services/adequacy/common_cause.py` (`conditional_availability`), `pypsa-gui/backend/routers/results.py` (`_fmeca_payload`)
