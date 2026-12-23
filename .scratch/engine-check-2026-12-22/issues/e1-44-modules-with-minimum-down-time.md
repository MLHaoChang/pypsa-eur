<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-44 A plant of several modules with a minimum down time never runs more than one module

Status: ready-for-agent (session_01G7qCunu65TwcJf3FSH2pXE, solved together with E1-40)
Rank: A (GK A)
Found by: GK A (74), 2026-12-23, in PyPSA's own on/off solve. A single unit is not affected.

Two modules of 10 MW, load 20 MW: the plan runs 10 MW with a minimum down time and 20 MW without one. The rest is bought or built elsewhere, so the plan is too expensive.

## Fix

E1-40 (each module as a unit of its own) solves it. If E1-40 cannot land soon, refuse or name the case instead of returning the wrong plan.

## Tests with values that must come out

- The example with a minimum down time of 1, 2 and 5 hours: 20 MW served, the same cost as two separate units of 10 MW.
- The same with minimum up time only, and with both.
- Old results of such plants read as out of date.
