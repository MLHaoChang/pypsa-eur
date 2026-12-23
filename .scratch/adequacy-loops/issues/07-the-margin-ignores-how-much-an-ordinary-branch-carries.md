<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 07 — The reserve margin ignores how much an ordinary branch can carry

Status: needs-triage
Rank: A
Blocked by: 06 (E1-31)
Gated: GK A; the plan goes to the gatekeeper first
Likely files: pypsa-gui/backend/services/solver/adequacy.py; pypsa-gui/backend/services/solver/firm_power.py; pypsa-gui/backend/services/solver/solve_rules.py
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
- An extendable branch enters with its size as a variable, or is refused by name; it is never taken as built.
- The constraint in the solve and the check before it use the same figure, and so does the firm-power rule.
- A stored plan whose figure changes reads out of date (a solve rule).
- The firm capacity of the nine shipped templates before and after.
