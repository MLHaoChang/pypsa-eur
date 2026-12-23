<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-41 The outage simulation leaves out cable and transformer losses

Status: ready-for-agent
Rank: A (GK A2: makes a site look better supplied than it is)
Found by: the builder of E4-38 and E4-40

The study adds demand up as metered at the load. What a cable or transformer loses on the way (a Link's efficiency below 1, a line's resistance) is nobody's demand.

**Case:** the microgrid's hospital feeder (0.035 MW): 0.56 h/yr as the engine has it, 0.66 h/yr with the losses.

**Do:** agree the rule with GK A2 first. Proposal: demand behind a Link is divided by the Link's efficiency on its way to the supply; with several ways, the way with the least loss gives the least the demand can be. Say in the result which side of the true value that is. Take one rule for the simulation, the analytic count and the connected-network check (`mc.py`, `copt.py`, `connected.py`), and the same losses that the plan itself uses. Conversion links (heat pump, chiller, electrolyser) are not losses.

**Order:** after E4-38 and E4-40.

**Done when:** a hand-calculated feeder with 5 % loss agrees in all three; stored studies read as out of date; the nine templates are shown before and after.
