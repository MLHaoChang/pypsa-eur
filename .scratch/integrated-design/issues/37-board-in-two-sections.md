<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 37 A switchboard in two sections as a unit on offer

Status: needs-info; first the question to GK A2 below, then a plan
Size: M
Review: GK A2, GK GridSpine, finance gatekeeper
Blocked by: 01 (P0's PR 2), 06

**Goal:** The search can choose and price a board in two sections with a coupler, at any site and for any board.

**Why:** with every effect of known size counted (issue 01, condition 12), adding generators never brings the upper end under 3 h/yr on the data centre or the microgrid, since each one adds its own connection. P0 can only name the remedy, not offer it.

## Conditions

1. Offered for every board that several units or loads share, read from the network, not by template.
2. Its effect follows from the layout: which units and loads hang on each section, what one section carries alone, and the coupler's own faults (one that takes out both sections included).
3. **A load fed from one section only is still lost with that section.** So the offer states whether each critical load gets a second feeder and breaker, and prices them. The breaker that alone feeds a load (0.30 h/yr each) stays until then.
4. Price per part, bays, coupler and second feeders, with sources; assumed where none is found.
5. In the first slice's method it changes the switchgear line; with issue 07 it is a real network state. Never both.

## Question to GK A2

How much of the line does it take away, first with single-fed loads, then with loads fed from both sections, and which published coupler data hold?

## Until it is there (P0)

The result names the remedy without a figure or a price, and says how much of the goal the effects of known size take alone, so that nobody adds generators in vain.

## Tests, each with a mutant that fails it

- Two sections, load on one: that section's fault still counts for it.
- Load on both: one section's fault does not count, a coupler fault that takes both does.
- A site with one unit on the board: not offered.

## Templates (ALL-TEMPLATES-1)

To be filled in by the plan, all nine; data centre and microgrid first.
