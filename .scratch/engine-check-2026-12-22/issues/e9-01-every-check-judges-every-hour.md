<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E9-01 — Campus checks judge a few chosen hours and can miss a failing one

Status: ready-for-agent
Rank: A

The campus study judges about 15 of 168 hours per period. The full measurement is in `../e9-critical-hours.md`; scripts are in `../repro/e9/`. The island frequency check has its own issue (e3-09) and builds the shared hour choice first.

## What is wrong

- A shipped template: in `eh_datacenter`, the loss of `GENSET_NEW` reads "pass" and overloads the grid transformer in 41 of 168 hours (107.5 % at worst).
- Hand cases turn a pass into a fail for transformer size, compensation, cable loading, campus voltage, the N-1 re-check of the investment, droop, island flow, relays, UPS bridge energy and planned islanding.

Causes: the ranked quantity is not the judged one (MW ranked, MVA judged; cable current, voltage, Mvar and UPS energy not ranked at all); each quantity is ranked alone; `min_island_inertia` counts a flag and picks no hour; island checks and the N-1 screen use only part of the chosen hours.

## What to build

1. Every check judges every hour of the study. Run time of several hours is accepted, with progress and a stop.
2. A cheaper first look is allowed only where it can never leave out a failing hour, with the reason written next to it and a test against every hour.
3. Sizing takes the worst hour of the quantity it is judged by, not of its MW.
4. The result reports the number of failing hours and the worst one, per check.
5. Older studies read out of date.

## Split

- PR 1: load flow, voltage, transformer, cable and compensation sizing.
- PR 2: N-1 screen and the investment with its re-check.
- PR 3: island flow, relays and lowest fault level, UPS bridge energy, planned islanding, droop; the inertia count.

Each PR starts with the hand case of `../repro/e9/handcases.py` as a failing test and ends with a before/after table for the nine templates.
