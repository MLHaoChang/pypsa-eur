<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-23 — The only feed of a load is counted only when it is a link to a load that must stay on

Status: ready-for-agent; partly done, checked 2026-12-30; left: Switched-off or parallel feeder links are now read, but the size of lines and transformers feeding critical load is still not checked.
Rank: A
Area: E4, Monte Carlo, hub study, screening

**What is wrong.** When the only feed of a load fails, the load is cut off. The hub study counts this (`critical_feeders`) with two limits:
- only for feeds entered as a PyPSA Link; a Line or a Transformer is not looked at;
- only for loads on a bus marked "must stay on" (`eh_critical`).

Outside these limits every figure is too low, and a goal can read "met".

**Not yet reproduced:** read from `critical_feeders.critical_feeder_rows`. First step: a two-bus example with a Transformer and one with an unmarked load, against full enumeration.

**Until then (E4-13).** The tab's run, both sizing loops and the study withhold "met" where such a feed has an outage rate. A feed without outage data does not withhold it, but the verdict names it.

**Fix.** The study, the run, the loops and the screening count the outages of every single feed, whatever its type and whether or not the load is marked. A feed without outage data widens the range. Comes straight after E4-13.

## Two parallel feeders count as if each could carry the whole load

Rank A: a false pass, in the hub study too. Found in E7-02's review. `repro/e13/parallel_feeders.py`: a 2 MW load that must stay on, two links from the site's hub, outage rate 0.005 each.

| Feeders | The study adds | By hand |
|---|---|---|
| Two of 2 MW | 0.219 h/yr | 0.219 h/yr |
| **Two of 1 MW** | **0.219 h/yr** | 87.4 h/yr, short whenever either is out |
| **Two of 2 MW, one switched off** | **0.219 h/yr** | 43.8 h/yr |

**Cause.** `critical_feeders.critical_feeder_rows` multiplies the outage rates of all feeders of a load. It reads neither their sizes nor `active`.

**Fix.** Switched-off feeders are left out. Of the others, every state is counted with the size that is left, against the load of each hour.
