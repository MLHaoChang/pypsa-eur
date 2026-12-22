# 05: The sizing gives battery cells 25 years, the finance step 7 to 12

Status: needs-info

Found while explaining the table of REAL-RATE-1 (issue 01). Not caused by it: on master since battery wear was switched on in the finance step (DC45-DEGR-ON-1). A lower real rate makes batteries cheaper in the sizing, so it shows more.

- Sizing: a battery's yearly cost spreads the cells over their stated life (`inv_energy_lifetime`, 25 years) and charges nothing for cycling (`marginal_cost` 0 in the hydrogen hub).
- Finance step: `services/finance/degradation.py` counts the cycles of the solved week and lets the cells last until 80 % state of health: 10 years in the hydrogen hub (388 cycles a year), 7 in the hybrid plant, 12 in the staged data centre. It then buys the cells again.

So the sizing buys batteries the finance step counts as a loss. Sized again with the finance step's own cell life (one run each, on `6590ef4e`):

| Template | Cells 25 years: battery, NPV after tax | Cells at the wear life: battery, NPV after tax |
|---|---|---|
| hybrid plant | 46.8 MW, EUR 8.81 m | 7 years: none, EUR 28.75 m |
| hydrogen hub | 2.1 MW, EUR -3.41 m | 10 years: none, EUR -2.07 m |

Limits: the wear life depends on how hard the battery is cycled, so a small, lightly used battery may still pay; one run at a fixed life does not find it. The wear curve is a generic placeholder ("assumed" in the report).

## Options

1. The sizing charges for wear: cost of the cells per MWh cycled, from the same curve, and the stated life stays the upper limit. One solve, and the plan itself cycles less. Double counting between the yearly cost and the wear charge has to be excluded.
2. Solve, take the wear life, solve again until it settles. Same curve, no new cost term, two or more solves; it can jump between "battery" and "no battery".
3. Name it only: a line beside the result when the wear life is shorter than the life the sizing used.

Engine work for GK A2 and GK finance; its own PR.
