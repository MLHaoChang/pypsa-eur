<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 06 — A supply that cannot reach the site counts in full once its outage data is entered

Status: done
Rank: A
Blocked by: #3226 (`_open_edges`)
Gated: GK A; the plan goes to the gatekeeper first
Likely files: pypsa-gui/backend/services/solver/adequacy.py; pypsa-gui/backend/services/solver/solve_rules.py; a test beside pypsa-gui/backend/tests/test_margin_open_tie.py
Type: bug

## What

The reserve margin caps a supply behind a `grid_import` Link at what that Link lets in. `_import_topology` finds the Link by walking the network from the supply. When an ordinary branch on the way is shut in every hour, the walk ends before the Link, the supply's bus is taken for an island of its own, and the supply keeps its full credit.

By hand: a load of 60 MW, a diesel of 50 MW at the site, and 70 MW of wind behind an ordinary cable, then a 40 MW grid import, no outages.

| Cable | Firm capacity |
|---|---|
| open | 90 MW (50 + 40) |
| shut in every hour | 120 MW (50 + 70), should be 50 |

So shutting a cable raises the firm capacity. #3226 leaves such a supply out only when it has no outage data. Whoever answers that check by entering the data gets the full credit. Found in the review of #3226; it was on master before.

## Acceptance

- A supply from which no open branch leads to a load or a critical bus in a period counts 0 MW in that period, whatever its outage data. `_open_edges` finds these.
- A supply on an island with its own load keeps its credit, as today.
- The margin constraint in the solve and the check before it use the same figure.
- A stored plan that counted such a supply reads out of date (a solve rule).
- The firm capacity of the nine shipped templates before and after.

## Done

GK A ruled that a supply counts by the hour, over the peak hours (E1-31): the hand case gives 49.5 MW with 1 % outages when the cable is shut, and 87.45 MW when it is shut in one of 24 peak hours. The N-1 firm-power rule counts a unit only when it reaches the site in every hour. What a branch can carry is issue 07.
