<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-37 A rare outage of a must-stay-on bus's feeder is not counted for the hub that lives on a plant at that bus

Status: ready-for-agent
Suggested rank: A (false pass), narrow
Builder: the one of E4-28/29, in the same PR

**Where:** `rare_outages._chains` (#3136) leaves out a must-stay-on bus's feeders, because their closed form covers the bus's own load. It does not cover the hub losing what a plant at that bus sends it. By GK A2's reading, `enough_draws._pocket_lines` (#3230) has the same gap.

**Example** (the builder ran #3136 and #3179 merged locally): bus load 10 MW for 2 h a day; a plant there gives the hub the 5 MW it lacks 8 h a night; feeder out 1e-3, 500 h repairs; goal 2 h/yr. Result: "pass", upper end 0.73 h. True: 2,920 h x 1e-3 = 2.92 h.

**Done when:** the example does not pass and its upper end is at least 2.92 h; nine templates before and after; one shared function serves both #3136's lines and #3230's.

**Templates:** none has such a plant today. Both data centres: the transformer only leads inwards and no generator is behind it. Microgrids: nothing behind the feeder. The others have no feeder to a separate must-stay-on bus.

GK A2 does not want #3136 or #3179 held for it.
