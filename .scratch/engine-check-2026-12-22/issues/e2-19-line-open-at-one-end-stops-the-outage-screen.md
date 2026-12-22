<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-19 A line that is open at one end stops the outage screen

Status: ready-for-agent
Rank: C
Size: S

**What.** With one end of a line opened by a switch, the outage screen, the connection check and the connection capacity stop with a message from the solver library:

> SecurityAnalysis::compute: Size of the Vinit should be the same as the total number of buses. Currently: Vinit: 4 and there are 3 buses.

pandapower solves the same grid. Found by the reviewer of #3140, the same on master 5e64adbec8 and on that branch.

**Line.** `gridspine/static/contingency.py` (`gridmodel_for` and its callers): pandapower adds a bus of its own for the open end, lightsim2grid does not.

**Who can meet it.** Networks with a line switch that is open at one end only. Neither the 39-bus case nor a drafted campus file has one today; the switches being added to the campus file (#3100, #3112) can bring them.

**Direction.** Take the start voltages of the solver library's own buses, or say in our own words which line is open at one end and that the screen does not cover it.

**Test.** Two parallel lines, one open at one end: the screen gives pandapower's loadings, or refuses by the line's name.
