<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 07 — The reserve margin and the outage studies ignore how much an ordinary branch can carry

Status: ready-for-human; partly done (#3280), checked 2026-12-30; left: The reserve margin now respects what ordinary lines can carry, but the firm-power rule and the outage studies still ignore it, and sizing behind a grid import is still refused.
Rank: A
Blocked by: 06 (E1-31)
Gated: GK A; the plan goes to the gatekeeper first
Likely files: pypsa-gui/backend/services/solver/adequacy.py; pypsa-gui/backend/services/solver/firm_power.py; pypsa-gui/backend/services/solver/solve_rules.py; pypsa-gui/backend/services/adequacy/supply_reach.py; pypsa-gui/backend/services/adequacy/mc.py
Type: bug

## What

The margin caps the supply behind a `grid_import` Link at what that Link lets in. An ordinary Line, Transformer or Link is only open or shut: once open, it passes any amount.

By hand, from GK A's review of E1-31: a load of 60 MW, a diesel of 50 MW at the site and 70 MW behind a cable, then a 40 MW grid import. Outage rate 1 % on both units, 0 on the import.

| Case | Counted (MW) | Right (MW) |
|---|---|---|
| 10 MW cable to the 70 MW, behind the import | 89.1 | 59.4 |
| the same cable straight to the site, no import | 118.8 | 59.4 |
| cable that may be built (0 MW today), no import | 118.8, even if the solve does not build it | what the built cable carries |
| cable shut, 1 MW load beside the 70 MW | 118.8 | 50.5 at most |

The last row is why a supply on an island with a load of its own keeps its full credit in issue 06: that is right only until this one is done.

## The outage studies

Measured or read by the builder of E4-38, with that fix in:

- **Simulation and analytic table:** a supply counts in full in every hour with an open path to a load, whatever the path can carry. The notes name a supply larger than the open branches at its own bus, but not a narrow branch further on, nor two supplies that share one branch.
- **Co-optimisation:** the same, without the note. A branch still to be sized counts as open at its largest permitted size, so a scenario can rest on a supply behind a cable that the plan does not build.

Measured with the simulation: 60 MW load, 50 MW diesel at the site, 70 MW behind a 1 MW cable that is always open, then a 40 MW import, outage rates 1 %, 24 hours, 4,000 draws. It gives 0.2355 h of lost load. At most 51 MW can reach the load, so all 24 h are short. The analytic table and the co-optimisation are not measured on this case.

GK A's four cases in the simulation (24 h, 4,000 draws) and the analytic table, lost load per day:

| Case | Simulation | Table | Right |
|---|---|---|---|
| 10 MW cable, behind the import | 0.225 h | 0.24 h | 0.48 h |
| 10 MW cable straight to the site | 0.235 h | 0.24 h | 0.48 h |
| cable that may be built, not solved yet | 0.235 h | 0.24 h | depends on what is built |
| cable shut, 1 MW load beside the 70 MW | 0.235 h, reads "not decided" | 0.24 h | 24 h |

By hand for the first two: 50 + 10 MW cover the load exactly, so it is short when either unit is out, (1 − 0.99²) × 24 h.

## A way over another carrier

A supply can reach the grid import over another carrier: an electrolyser at its bus, hydrogen, a fuel cell at the grid bus. Issue 06 counts such a supply as 0 and names it, because what arrives depends on the size and losses of the plants on the way, and the import's cap follows electrical branches only. With the 70 MW of the first table behind such a way, the margin counts 49.5 MW.

A way over another carrier straight to the site still counts in full, whatever the size and losses of the plants on it.

## The nine templates

Four have an ordinary branch between their supply and a critical bus. None of these branches is smaller than the peak load behind it, as shipped.

| Template | Branch | Rating (MW) | Peak load behind it (MW) |
|---|---|---|---|
| `eh_datacenter`, `eh_datacenter_staged` | `site_transformer` | 80 | 37.5 |
| `eh_microgrid` | `hospital_feeder` | 10 | 1.7 |
| `eh_microgrid_staged` | `hospital_feeder` | 10 | 2.0 |

`eh_ipp_hybrid` has one ordinary Link, `grid_export` (70 MW), which leads away from the site. The two hydrogen hubs, the concentrator and the ammonia plant have none between electrical buses.

## Acceptance

- The four cases above give the right column.
- A supply that comes over another carrier counts with the sizes and efficiencies of the plants on its way, and stays under the import's cap. This replaces the 0 of issue 06.
- An extendable branch enters with its size as a variable, or is refused by name; it is never taken as built.
- The simulation, the analytic table and the co-optimisation count no more of a supply than its way to the load can carry: the 1 MW case gives 24 h.
- The constraint in the solve and the check before it use the same figure, and so does the firm-power rule.
- A stored plan whose figure changes reads out of date (a solve rule).
- The firm capacity of the nine shipped templates before and after.

## Done for the reserve margin

MARGIN-HOUR-1 (GK A; the owner confirms it): each peak hour has a factor of its own, the largest one by which its actual loads can grow together, each branch at its limit. The lowest factor, times the peak, is the firm capacity (`services/solver/deliverable.py`, `margin_flow.py`). The check, the solve and the results use the same equations; a branch to be sized is a variable in the solve.

| Template | Fixed fleet before → after (MW) | Highest reachable before → after (MW) |
|---|---|---|
| `eh_datacenter` | 81.25 → 80.67 | 149.45 → 148.68 |
| `eh_datacenter_staged` 2030 | 96.42 (unchanged) | 232.82 → 196.76 |
| `eh_datacenter_staged` 2035 | 96.42 (unchanged) | 301.02 → 235.64 |
| `eh_microgrid` | 18.07 → 18.01 | 44.17 → 44.04 |
| `eh_microgrid_staged` 2035 | 18.07 (unchanged) | 80.31 → 75.42 |

The other periods and the other five templates are unchanged. The fixed fleet falls by the losses of the feeders (0.99 and 0.98): the figure is what arrives at the load.

## Still open

- **The firm-power rule** counts a unit in full over any open branch. Its own plan goes to GK A.
- **The outage studies**: the simulation, the analytic table and the co-optimisation, after E4-35, E4-38 and E4-40. The plan goes to GK A2.
- **A supply or a cable to be sized behind a grid import** is still refused by name.
- **Rings of lines**: issue 09.
- **What the hour that decides costs**: issue 10.
- Left out of the figure: reactive power, the outage rates of ordinary branches, and the power that hydrogen or heat demand takes from the plants on the way.
