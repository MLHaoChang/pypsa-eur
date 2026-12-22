<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E7-02 (A): the reliability screening counts the mainland or grid supply in full, although the link to it is open or smaller

Status: needs-triage
Area: E7 chain; the engine is E4's (its lead 1, there untested)

On a project that joins the grid through a Link, the COPT screening puts all units on one bus. It counts the supply behind the Link at its own size and ignores the Link: open or closed, its MW and its outage rate.

| Project, as shipped and solved | Screening shown | Right (enumeration, no storage) | The hub study's own screening of the same solve |
|---|---|---|---|
| Microgrid, tie normally open (`p_max_pu` 0), 100 MW supply behind it | **0.0 h/yr** | **138.55 h/yr** | 138.55 |
| Data centre, 40 MW import link (outage rate 0.002), 500 MW supply behind it | **0.0020 h/yr** | **0.529 h/yr** | 0.527; 0.5305 with the import exact |

**Who sees it.** The Reliability tab's chip "COPT screening, LOLE 0.0 h/yr", the FMEA rows (severity and criticality of all three diesels 0 EUR), and the report's COPT chapter (0.000 and 0.002, read in the stored reports). By the code, not run: the assistant's `get_copt`. The workbook's FMEA sheet takes the hub study's figures once that study has run. No note names the Link. The same page's hub study says 87.6 h/yr (the hospital feeder's own outage) and "fail".

**Reproduce.** `harness/e7_chain.py mg <out>`, then `harness/e7_lole.py <mg/network.nc>`: every hour, all 2^n states of the units with an outage rate, must-take output netted.

**Line.** `services/adequacy/copt.py` `fleet_and_residual`: every generator on an electrical bus joins the fleet. The study first takes the hub side, with the Link as a unit.

**Fix.** `/copt` uses the study's scope (hub side, Link as a unit with its MW, availability and outage rate); where there is no hub, it says that branch limits are not modelled. Test: the two rows above, with the enumeration in the test.

**Checked.** Not fixed by #3085 (same two figures on its head). The Monte Carlo tab also reads 0.0 h/yr and "pass" on the microgrid, but does name the open tie as not counted and the hospital feeder as not sampled.
