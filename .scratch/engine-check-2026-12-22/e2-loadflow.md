<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2 Load flow and faults

Started 2026-12-22 on master 0f35efbb. "Checked" means that something other than the engine gave the same number.

## Findings

| # | Finding | Rank |
|---|---|---|
| [E2-01](issues/e2-01-ieee14-template-impedances-read-as-ohms.md) | The IEEE 14-bus template loses 0.03 MW where the case loses 6.8 MW | A |
| [E2-02](issues/e2-02-ac-losses-count-hours-without-a-solution.md) | The AC loss totals include hours whose power flow found no solution | A |
| [E2-03](issues/e2-03-ac-power-flow-fails-on-a-bus-without-a-generator.md) | The AC power flow fails with "None" on the data-centre, hydrogen and microgrid templates | C |
| [E2-04](issues/e2-04-ieee39-template-ac-power-flow-never-converges.md) | The AC power flow finds no solution in any hour of the IEEE 39-bus template | C |
| [E2-05](issues/e2-05-ac-power-flow-serves-load-the-optimisation-did-not.md) | The AC power flow serves load that the optimisation left unserved | B |

Known, not repeated: the chosen slack bus is ignored and a grown transformer keeps its old impedance (GridSpine coherence 11).

## 1. AC power flow (`ac_pf_service.py`)

| Figure | Unit | Where | Recomputed with | Result |
|---|---|---|---|---|
| Bus voltage and angle, PQ, PV and slack buses | pu, rad | `buses_t.v_mag_pu`, `v_ang` | IEEE 14 bus: published bus table and an own Newton solver | equal: 2e-8 pu, 2e-6° against the own solver; 0.0013 pu, 0.017° against the rounded table |
| Active and reactive flow at both ends of 20 branches | MW, Mvar | `lines_t`, `transformers_t` p0, p1, q0, q1 | same | equal, 1.4e-5 MVA |
| Slack power and losses | MW | `generators_t.p` | same | 232.39 and 13.39 MW, equal to the published case |
| Generator reactive power | Mvar | `generators_t.q` | same | equal, five machines |
| Tap on either side, pi and T model, magnetising branch, phase shift 0, 30, -150° | pu | `transformers_t` | admittance matrix by hand, Gauss-Seidel | equal in 12 of 12, 4e-14 pu |
| Storage unit, store, shunt, second island with the same branch types | MW | `*_t.p` | power balance by hand | equal |
| Generator reactive limits | Mvar | none | - | not applied: PyPSA's flow has no limits, and the app states none (to be judged with the voltage figures) |
| Losses total and share | MWh, % | `results/losses.py` | sum by hand | equal when every hour converges; otherwise E2-02 |
