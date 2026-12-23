<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 09 — In a ring of lines the reserve margin counts more than the power flow delivers

Status: needs-triage
Rank: A
Blocked by: 07
Gated: GK A; the plan goes to the gatekeeper first
Likely files: pypsa-gui/backend/services/solver/deliverable.py; pypsa-gui/backend/services/solver/margin_flow.py
Type: bug

## What

Since issue 07 the margin counts each branch up to its own limit and lets the power choose its way. In a ring of Lines or Transformers it can't: it splits by impedance, so a weak line holds back the strong ones beside it.

Measured on three buses with equal impedances and no outages: 200 MW at a, the load at b, a 10 MW line a–b and two 100 MW lines a–c and c–b.

| | MW at the load |
|---|---|
| Reserve margin | 110 |
| PyPSA's power flow | 15 |

Before issue 07 the margin counted all 200 MW. Until this is done, the check (`reserve_margin_ring`), the results, the workbook and the study report warn about a ring in which a line can reach its limit, and name its branches. No template has a ring of lines between electrical buses: their ordinary branches are single Links and feeders (issue 07).

## Direction

Add the voltage law per cycle to the equations, for the sum of the flows of all weights on each line. With a line to be sized the impedance depends on its size; PyPSA's own solve keeps it fixed per iteration, so take the same.

GK A asks for the plan first, with:

- lines of fixed size first: one equation per ring and hour on the total net flow, not per availability,
- what happens to an impedance that changes with the size,
- hand cases: the ring above, and two parallel transformers with unequal impedances,
- a comparison with PyPSA's linear power flow on random meshed networks.

## Acceptance

- The ring above gives 15 MW, in the check, the solve and the results.
- A network without a ring keeps its figure.
- The warning goes, in all four places.
