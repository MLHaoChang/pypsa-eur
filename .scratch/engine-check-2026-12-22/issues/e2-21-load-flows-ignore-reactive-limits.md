<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-21 Load flows hold a voltage that the machines cannot hold, and do not say so

Status: fix for the outage screens, the connection check and the capacity in #3306 (open); the AC power flow of the app still to do
Rank: A (a voltage limit reads as met that is not: 118-bus grid, 0.929 pu shown, 0.886 pu with the limits)
Size: M

**What.** A machine that controls its voltage gives whatever reactive power that takes, without a limit, in the project's AC power flow and in the outage screens. The voltage stability study of the same grid does apply the limits (`voltage_stability.py`, `enforce_q_lims=True`), so two studies of one grid can show different voltages.

**How much, on the published cases with their published limits.**

| Case | Beyond a limit | Largest effect on a voltage |
|---|---|---|
| IEEE 14-bus template of #3160, 24 hours | a machine in 9 hours | 0.002 pu |
| IEEE 39-bus template of #3160, 24 hours | a machine in 19 hours, most below their minimum | BUS_32: 0.984 pu shown, 1.016 pu with limits (hour 0) |
| IEEE 39-bus case, each of 35 lines out, load 100 and 105 % | not counted | lowest voltage 0.926 pu shown, 0.920 pu with limits |

No case crosses 0.95 or 0.90 pu because of it, and every outage that solves without limits solves with them. A grid short of reactive power would show more: there the limits decide whether the voltage holds at all.

Recomputed with: PyPSA's flow with an own switch from "holds its voltage" to "gives its limit" (templates); pandapower with and without `enforce_q_lims` (outages).

**Who meets it.** Projects with a generator set to hold its voltage: the grid templates, imported grids. A project drafted in the app has one such machine, the slack. The campus load flow gives its units a fixed reactive power, so it is not affected.

**Lines.** `pypsa-gui/backend/services/ac_pf_service.py` (PyPSA's flow has no limits); `gridspine/static/contingency.py:515`, `:613` and the outage loop on lightsim2grid.

**Fix, proposed.**
1. Outage screens, connection check, capacity: the limits of the net, as the voltage stability study does.
2. AC power flow: compare each machine's reactive power with its limit where one is stated, and name the machine and the hours beside the voltages. Where none is stated, say so.

**Test.** One line, one machine: with 20 Mvar of limit against a need of 30 the voltage falls to the hand value.
