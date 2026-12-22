<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-10 — The schedule's bay count leaves out the grid connection and the compensation

Status: needs-triage
Rank: A
Area: E6

## What is wrong

The schedule says "one bay per connection at the bus", but counts only transformers, cable runs and units. The grid connection at the PoC and each compensation bank are missing. The campus investment counts both (`campus_invest._bays`), so two screens of one study show two counts for one busbar.

## Reproduction

Runs: `repro/e6/e6_p2_runs.py <out>` first (one campus study per template), with `PYTHONPATH` = `pypsa-gui/backend` and the repo root. Then `repro/e6/e6_09_10_11_schedule.py <out>`.

PoC busbar, bays. Hand count from the single-line model: the grid line and the site transformer.

| Template | Schedule | Hand | Bought | Schedule short by, EUR |
|---|---|---|---|---|
| Data centre, both | 1 | 2 | 2 | 343,600 |
| Concentrator, staged | 1 | 2 | 2 | 343,600 |
| Microgrid, both | 1 | 2 | 2 | 69,000 |
| Hydrogen hubs, ammonia (220 kV) | 1 | 2 | not listed, E6-11 | no price |
| Hybrid plant | 2 | 3 | 3 | 343,600 |

The hybrid plant's figures also count its one connection twice, which is known (open PR 3120). All other busbars match the hand count, except the phantom bay of E6-09.

Compensation: data centre with its loads at power factor 0.55. The schedule lists a 14 Mvar bank, "Not priced", with no bay for it (33 kV bus: 9, hand 10). The library has a price for capacitor banks (20 Mvar, 147,600 EUR), and the investment buys that one.

## Who sees it

Equipment schedule: quantity, cost and total; its Excel file and the chat answer.

## Line at fault

`pypsa-gui/backend/services/equipment_schedule.py` 456 (`_bays`), 420 (`_reactive`, no price).

## Fix

Use one bay rule for both, the investment's, and add the filter branches. Count the schedule's own compensation row.

Open choice: both rules count one bay per parallel cable run. Three runs of one feeder usually share one breaker. On the microgrid's hospital feeder with three runs that is 2 x 2 bays, 161,200 EUR. See Owner choices in `../e6-site.md`.

## Test

For every template the schedule's bays equal the investment's for the same campus file. It fails today, so it stays out of the suite.
