<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 54 The off-grid plan counts the units of a genset that stand still

Status: needs-triage
Size: S to M
Blocked by: issue 49
Review: GK GridSpine
Source: the review of issue 49, 31 December; GK GridSpine asked for an issue of its own. The check was run, the row is read from the code

## What is wrong

In an hour that already runs without the grid, the frequency check counts only the units of a genset that run (OFFGRID-DIESEL-1). The rows of the plan count the whole genset, its load step and its droop gain. So the plan can allow an hour that the check then fails. That is no false pass, but the plan comes out too small. It was so before issue 49 too.

## Example

One hour off the grid, limit 1 Hz: load 11 MW, PV 9 MW, a battery of 10 MW at 0 MW with a droop of 4 %, a genset of 10 MW at 2 MW with a droop of 4 % and a load step of 50 %. The PV is lost.

| Genset | Settled deviation in the check | Verdict |
|---|---|---|
| one unit of 10 MW | 0.90 Hz | passes |
| four units of 2.5 MW, one runs | 1.70 Hz | fails |

The row for the loss of the PV (`Island-e5-up`) credits 5 MW of the battery and 5 MW of the genset in both cases, against 9 MW.

## Wanted

1. In these hours a genset of several units counts with the units that run: their room, load step and droop gain. The number of running units is a whole number, and the plan is linear. A bound from the genset's output, as issue 49 has it for a surplus, holds downward. Upward it needs a choice, with its cost measured on both microgrid examples.
2. Until then the plan says that it counts the whole genset.
3. With the running units known, a surplus can count their whole rating too. Issue 49's bound from the output is safe but stricter than the check by up to one unit's gain. Example (review of #3635): 50 Hz, 1 Hz allowed, a 10 MW battery at 4 % droop, a genset of 4 × 2.5 MW at 8 % droop giving 2 MW from one unit. The plan allows 5.000 + 0.500 = 5.500 MW of lost export, the check 5.000 + 0.625 = 5.625 MW, so a fixed export of 5.56 MW has no plan though it passes. A running unit counted too many would be unsafe here, so this side takes the units that carry the output, never `output + unit`.

## Tests

The example above, against `campus_frequency_study` with the connection open: the plan may not run the hour with four units.

The export of 5.56 MW in point 3: the plan finds it, and refuses 5.63 MW.
