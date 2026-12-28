<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 03: A small feeder is relieved by the battery behind it without a stated control

Status: needs-triage

Rank B, from GK A2's renewal of #3126.

At a grid connection, a battery relieves an overload after a failure only through a stated automatic control (BATTERY-RELIEF-2). Behind a feeder inside the site that is too small, a battery helps without one. The physics is the same: something has to start the battery within seconds.

**Wanted:** the same rule for both, or a sentence that says why a feeder differs. The control's field "Connections it watches" would then offer feeders too.

**Where:** `services/adequacy/critical_feeders.py`, `services/adequacy/grid_connection.py`.
