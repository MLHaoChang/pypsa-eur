<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 08 — Adding a less available unit behind a grid import lowers the firm capacity

Status: ready-for-human; partly done (#3280), checked 2026-12-30; left: The random-network test with unequal availabilities (adding a unit never lowers the figure, shutting a branch never raises it) is not there any more.
Rank: B
Blocked by: 06 (E1-31)
Gated: GK A; the plan goes to the gatekeeper first
Likely files: pypsa-gui/backend/services/solver/adequacy.py (`_import_group_credit`); pypsa-gui/backend/services/solver/solve_rules.py
Type: bug

## What

The supplies behind a `grid_import` Link are credited as a group: min(U, C) × dU / U × A, with U their nameplate, dU their derated MW, C what the Link delivers and A its availability. The average availability dU / U is taken before the cap, so a unit that is rarely available pulls the others down.

By hand: a load of 60 MW, a diesel of 50 MW at the site, a 40 MW import, and behind it a gas unit of 40 MW and a unit of 100 MW that is available 20 % of the time. Outage rates 1 %, none on the import.

| Behind the import | Counted (MW) | Right (MW) |
|---|---|---|
| the gas unit alone | 89.1 | 89.1 |
| both units | 66.47 | 89.1 |

The formula errs on the low side. It was so before E1-31 and needs no shut branch, but it also means that shutting the weak unit's cable raises the credit.

## Direction

GK A: fill the import's cap with the most available units first. The gas unit fills all 40 MW, 40 × 0.99 = 39.6; the weak unit then adds nothing, which is still cautious.

## Acceptance

- Adding a unit never lowers the firm capacity, and shutting a branch never raises it, on random networks with unequal availabilities (`test_shutting_a_branch_never_raises_the_credit` uses equal ones because of this issue).
- `test_a_weak_unit_behind_the_import_lowers_the_credit` pins today's figure and has to change.
- The rows still add up to the period's firm capacity.
- A stored plan whose figure changes reads out of date (a solve rule).
- The firm capacity of the nine shipped templates before and after.

## Done

With issue 07: what the import passes is filled with the most available supply first, 89.1 MW in both rows. No template shows an effect. `test_a_further_unit_never_lowers_the_figure_and_a_shut_branch_never_raises_it` covers random sites with unequal availabilities.
