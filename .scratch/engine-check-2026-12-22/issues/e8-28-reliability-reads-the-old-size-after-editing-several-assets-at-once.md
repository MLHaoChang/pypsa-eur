<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-28 (A): reliability results use the old size after several assets are edited at once

Status: needs-triage

**What is wrong.** A solve writes a "solved size" next to every asset's own size, also for assets with a fixed size. Editing one asset clears its solved size. Editing several at once (`PATCH /api/network/_bulk`, also the chat's bulk edit) changes the size and leaves the old solved size. The reliability engines read the solved size first, so they answer for the plant before the edit. Nothing on the result says so: `edited_since_study` is false.

**Numbers** (`harness/e8_edit_after_solve.py`, through the app: two gas units, outage rate 0.1, load 100 MW, 24 hours; solved with 60 MW each, then both set to 110 MW):

| | Analytic | Simulated | By hand |
|---|---|---|---|
| Edited one by one | 0.24 h short | 0.22 h | 24 x 0.1^2 = 0.24 h |
| **Edited together** | **4.56 h** | **4.46 h** | 0.24 h |
| Edited together, solved again | 0.24 h | 0.22 h | 0.24 h |

The other direction is the dangerous one: units made smaller still read at their old, larger size. That direction follows from the same line and was not run.

**Line at fault.** `services/adequacy/copt.py` `solved_capacity`: for an asset that is not extendable it takes `p_nom_opt` before `p_nom`. Readers of that rule: the analytic and simulated reliability runs, the reliability diagram and the storage list. `services/network_bulk.py` `apply_bulk_update` leaves `p_nom_opt` in place. The campus draft has the right rule (`gridspine/producers/campus.py` `_rating`: a fixed asset has its own size).

**Also after "apply this design"** (`harness/e8_front_apply.py`: solved, trade-off study run, design with 50 MW gas and 50 MW clean applied, outage rate 0.05 each, load 100 MW, 4 hours). The apply writes its sizes through the same bulk edit and then clears only the hourly results. Here the error is on the optimistic side:

| | Hours short | Energy not served |
|---|---|---|
| **Shown after the apply** | **0.20 h** | **10.5 MWh** |
| After solving again | 0.39 h | 20.0 MWh |
| By hand | 4 x (1 - 0.95^2) = 0.39 h | 4 x (2 x 0.05 x 0.95 x 50 + 0.05^2 x 100) = 20.0 MWh |

**Fix.** Both sides: the bulk edit clears the solved size of a row whose size, limits or "may grow" flag changed, and `solved_capacity` takes `p_nom` for a fixed asset. Check assets split by build year first, whose parent carries the sum in `p_nom_opt`. Test: the table above, both ways of editing, larger and smaller.
