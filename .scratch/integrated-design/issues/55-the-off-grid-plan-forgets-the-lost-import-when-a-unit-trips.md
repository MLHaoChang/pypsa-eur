<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 55 The off-grid plan forgets the lost import when a unit trips

Status: ready-for-agent
Size: M
Blocked by: issue 49
Review: GK GridSpine, GK A2
Source: the second pass's random comparison of plan and check on #3635, 31 December. The check was run

## What is wrong

When the grid is lost in an hour with an import, the units on the site take the import over. The frequency check judges the next event (a load step, a unit that trips, the loss of the PV) from that state: each unit gives what it gave before plus its part of the import. The rows of the plan take the output before the grid loss. So the plan reserves too little for a unit that trips, and counts room that the takeover has already used. The plan can accept an hour that the check then fails. That is no false pass, but the plan comes out too small.

With an export it is the other way round: the plan is stricter than the check.

## Example

One hour, limit 1 Hz, droop 5 %: load 10.95 MW, PV 2.65 MW, two batteries of 10 MW at 3.68 and 3.21 MW, import 1.41 MW. After the grid loss each battery takes half of the import. The first battery then trips with about 4.4 MW, against a gain of the other one of 4 MW per Hz: it settles at 1.11 Hz and fails. The plan reserves for 3.68 MW and accepts the hour.

## Wanted

The rows for a load step, a unit that trips and the loss of the PV start from the state after the takeover, as the check does. The plan and its figures: `../plans/54-55.md`.

## Tests

The example above, against `campus_frequency_study`: the plan may not run the hour. The same hour with an export, and with a genset that stands still before the grid loss, where the plan may not be stricter than the check without a stated reason.
