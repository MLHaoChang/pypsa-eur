<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 09 — In a ring of lines the reserve margin counts more than the power flow delivers

Status: done (#3308); merged 2026-12-25, checked against master 2026-12-30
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

## Done

- The equations hold one more row per ring and peak hour: the net flows times their impedances add up to 0. PyPSA's own solve does the same. The check, the solve and the results share them (`deliverable.rings`).
- Rings are looked for per connected part in which every line lies on a ring. The law is left out only where no line of the whole part can reach its limit.
- Rings are found per period and per different peak hour, with the lines that are open then.
- The check and the solve take the impedance of today's size, as the dispatch does. The largest size is only a limit. The results take the impedance of the built size, so a margin that the solve met can read "not met". The results name the line then. E1-42 closes this gap.
- A transformer or a typed line to be sized that has 0 MW today has no impedance yet. The solve leaves it out, as PyPSA does. The check and the results name it.
- A plain line keeps its impedance in ohm in PyPSA, also with 0 MW today. The margin takes the same.
- A line that is shut is an open switch for the margin. PyPSA's dispatch keeps it in its ring (E1-41). The check and the results name such a line.
- `margin_rings` in `solve_rules` marks the plans that this can change.

Measured on the three buses above: 15 MW in all three places.

**Left out:** reactive power, and the angle of phase-shifting transformers, which PyPSA's solve ignores too.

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
