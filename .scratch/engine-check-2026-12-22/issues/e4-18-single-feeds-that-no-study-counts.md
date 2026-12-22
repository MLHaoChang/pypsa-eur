<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-18 — The only feed of a load is counted only when it is a link to a load that must stay on

Status: ready-for-agent
Rank: A
Area: E4, Monte Carlo, hub study, screening

**What is wrong.** When the only feed of a load fails, the load is cut off. The hub study counts this (`critical_feeders`) with two limits:
- only for feeds entered as a PyPSA Link; a Line or a Transformer is not looked at;
- only for loads on a bus marked "must stay on" (`eh_critical`).

Outside these limits every figure is too low, and a goal can read "met".

**Not yet reproduced:** read from `critical_feeders.critical_feeder_rows`. First step: a two-bus example with a Transformer and one with an unmarked load, against full enumeration.

**Until then (E4-13).** The tab's run, both sizing loops and the study withhold "met" where such a feed has an outage rate. A feed without outage data does not withhold it, but the verdict names it.

**Fix.** The study, the run, the loops and the screening count the outages of every single feed, whatever its type and whether or not the load is marked. A feed without outage data widens the range. Comes straight after E4-13.
