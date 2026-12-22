<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-26 (A, narrow reach): "the island cannot carry the hour" for an island that can

Status: needs-triage

**What is wrong.** In the islanded load flow a solar, wind or fuel-cell plant follows its voltage-reactive curve. Each round puts the full new value of the curve into the next load flow. When the plant is large beside the grid-forming battery and its curve has no flat part around 1.0 pu, the value swings further each round. The loop then ends with "the outer loops did not settle", or it drives the battery over its current limit on the way and reports "every grid-forming source is at its limit: the island cannot carry the hour". The second reason is a statement about the site, and it is false.

**Numbers** (`harness/e8_island_qv.py`: 25 MW load at power factor 0.9, battery 22 MVA, genset, curve 0.5 pu at 0.95 to -0.5 pu at 1.05):

| Solar plant | Engine | Same island, plant's output searched by bisection |
|---|---|---|
| 60 MVA | viable, 0.9937 pu | viable, 0.9937 pu |
| 80 MVA | not viable, "did not settle" | viable, 0.9945 pu, 4.43 Mvar, on its curve |
| 100 MVA | **not viable, "cannot carry the hour"** | **viable**, 0.9951 pu, 4.92 Mvar, on its curve |
| 150 MVA | not viable, "cannot carry the hour" | viable, 0.9961 pu |

With the app's default curve, which is flat from 0.97 to 1.03 pu, all six sizes agree. So the fault needs an edited curve or a voltage outside that range.

**Line at fault.** `gridspine/static/island_flow.py` `island_flow`: `net.sgen.at[i, "p_mw"], net.sgen.at[i, "q_mvar"] = p, q` takes the full step, and a source once marked as limited is never released.

**Fix.** Take part of the step (half, and less when the sign of the change flips), and settle the curves before a source is marked as limited. Test: the 100 MVA row.

**Beside it (D, no user reaches it).** `control_law_flow` in the same file has the same loop and returns "converged" when it runs out of rounds. Nothing in the app calls it.
