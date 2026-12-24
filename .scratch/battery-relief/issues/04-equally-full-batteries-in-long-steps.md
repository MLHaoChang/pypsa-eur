<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 04: Two equally full batteries, only one with a control, in long steps

Status: needs-triage

From the second pass on #3126, 2 of 180 random cases. Two batteries hold the same energy, only one has a control, and the need is close to their joint power. In a long step the engine shares the planned part between both, where many short steps let them take turns: short for 0.26 of the step and 1.65 MWh, against 0.15 and 2.86 MWh.

**Wanted:** batteries that may not take the rest serve the planned part first. `_TRADE` may then go.

**Where:** `services/adequacy/mc.py`, `services/adequacy/battery_relief.py`.
