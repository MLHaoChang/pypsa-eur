<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-04 The AC power flow finds no solution in any hour of the shipped IEEE 39-bus template

Status: fix in #3160 (open)
Rank: C
Size: S

**What.** 0 of 24 hours converge. The planning network turns all machines into fixed-power units with 0 Mvar (`control` "PQ") and drops line charging, the case's reactive loads and its transformer taps, so nothing holds the voltage. With the machines set to hold voltage (`control` "PV"), every hour tried converges (6 of 6, voltages 0.973 to 1.000 pu, 33.9 MW lost).

The screen says 0 of 24 converged, which is right, but not why, or that this template is made for the planning study and not for this flow.

**Line.** `gridspine/producers/pypsa_nodal.py:98` (`to_pypsa`: no `control`, `b`, `q_set` or `tap_ratio`), called by `project_templates/_build.py:265`.

**Fix.** Carry charging, reactive load, taps and the voltage setpoints of the case, and set the machines to PV; or refuse the flow on this template and name the cause.

**Test.** Hour 19 against the case's published solution.
