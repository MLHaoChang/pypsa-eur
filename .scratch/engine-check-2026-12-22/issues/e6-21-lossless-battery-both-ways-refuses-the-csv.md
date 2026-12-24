<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-21 Energy flows refuses the CSV when a battery without losses runs both ways

Status: ready-for-agent (session_01G7qCunhfVJssgNSWeBDojd), after E1-47
Rank: B proposed (a correct result is refused, no wrong figure); GK A confirms
Found by: second pass (18), reported 2026-12-24; not reproduced by the coordinator

A battery with 100 % efficiency both ways can charge and discharge in the same hour, because it costs the solve nothing. Energy flows (`services/results/energy_flows.py`, `soc_bad`) then reports "storage state of charge not reproduced" and refuses the CSV.

**Do:** reproduce first, and name the step that loses the overlap. The tracking follows both directions of the hour, so the state of charge is reproduced; a battery whose state really doesn't add up is still refused. Related: E1-19 (both directions for reserve). Test: the lossless battery, one with losses, and a real mismatch.
