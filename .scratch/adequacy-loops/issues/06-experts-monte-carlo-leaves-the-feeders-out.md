<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 06 — Expert's Monte Carlo leaves out the feeders of must-stay-on buses

Status: ready-for-agent
Size: S
Blocked by: none
Gated: GK A
Likely files: pypsa-gui/backend/services/adequacy/mc_loop_runner.py; pypsa-gui/backend/services/adequacy/loop_feeders.py
Type: task

Since E4-49 the sizing loops count the outages of a feeder that a must-stay-on load depends on, with the study's own functions (`loop_feeders.py`). Expert's Monte Carlo still leaves them out. It no longer calls a goal "met" in that case: it says "Not decided" and names the feeder (`range_certificate.hold_feeders`).

To do: let it count them too, so that it can decide.

- The headline hours and the goal go through `critical_feeders.compose`, `bound_undrawn` and `bounded_verdict`, as in the study.
- The ELCC and portfolio rows replay the headline run as their baseline (`baseline_key`). Either their baseline gets the pockets as well, or it stays without them and the headline is composed afterwards. The second keeps every ELCC figure as it is.
- Units on an assumed range run at both ends: the feeder's ends have to be among them.

Test: the staged microgrid, the check and the study on the same plan, draws and seed read the same hours.
