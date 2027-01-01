<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-60 Several batteries can take turns without end within one outage

Status: ready-for-agent
Rank: A (the hours short depend on it; no template has a battery with a stated control)
Engine revision: 24
Review: GK A2 + second pass
Blocked by: the refusal lands with batch 37; the full rule after #3299
Builder: the builder of #3277
Source: found by the interruptions builder, 24 December 2026, with a random search

## Problem

In the battery rule of #3126 (batch 37) all batteries serve the planned part of the load, the fullest first. With a grid connection in service, planned battery use and two or more batteries of which at least one has an automatic control, the one with the control can be the fullest. It then spends its power on the planned part and has none left for the failure. In the next step the other battery is the fullest and the first is free again. They swap from step to step, and within a long step at every 1 % of it (`_TRADE`).

## Evidence

- Flat load 13 MW, connection 5 MW, a 3 MW unit out, two batteries of 5 MW / 200 MWh, one with a control: this one outage gives 48 interruptions a week in 1-hour steps and 3,607 in 2-hour steps.
- Random search: only sites with such a mix exceed the most one outage can give (5 of 14,230 outages). All batteries held, or one battery with a control: none of 35,108.

## Impact

The number of interruptions is wrong for such a site. The hours short are wrong as well: 0, 7 or 19 h in the same outage, depending on which battery is the fullest (measured by the builder, 24 December). The fault comes in with #3126, so batch 37 may not land without withholding the hours short for such a site (small PR of the builder); the full rule follows after #3299.

## To do

1. Measure whether the hours short change with the step length.
2. Settle with GK A2 which battery serves the planned part first. Condition B3 says "in today's order"; a battery without a control may never give more than with nothing out. A candidate: batteries without a control serve the planned part first, so the ones with a control stay free for the failure.
3. Then lift the refusal in #3314.

## Acceptance

- [ ] The example above gives at most one interruption per outage, the same in 1-hour and 2-hour steps.
- [ ] The random search finds no outage above the most one outage can give.
- [ ] Templates: hours short unchanged, before and after in the PR.
