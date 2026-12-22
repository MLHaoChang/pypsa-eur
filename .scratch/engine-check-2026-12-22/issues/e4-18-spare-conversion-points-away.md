<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-18 — The spare conversion path of the redundancy options cannot bring power to the site

Status: ready-for-agent
Rank: A
Area: E4

Paths are under `pypsa-gui/backend/services/adequacy/` unless they start elsewhere.

**What is wrong.** Where a site has no conversion link, the option "N-1 conversion" adds a 50 MW generator behind a new link. The link runs from the site to the generator, one way, so the spare can never deliver.

**Reproduction.** `repro/e4c/e4c_redundancy.py` (100 MW load, 90 MW plant) and `e4c_templates.py` (the microgrid with its spare plant taken away).

| Case | Option in the app | The same option, link turned round |
|---|---|---|
| 100 MW load, 90 MW plant | **infeasible**; 0 MW through the link, 240 MWh a day short | not run; the spare holds 50 MW against 10 MW missing |
| Short microgrid | **infeasible** | builds 1.5 MW, 0 MWh short |

Second route: plain dispatch of the option's own network with shedding.

**Who sees it.** The redundancy table of the reference-design study, its review and report, and the option it selects. Hits every site without a conversion link: data centre and microgrid. On the hydrogen hub the option enlarges the electrolyser, which is a load; it cannot back up the site either.

**Line at fault.** `redundancy.py`, `apply_redundancy_scenario`, `n1_conversion`: `bus0=bus, bus1="eh_n1_conv_bus"`. `test_invented_spare_path_lists_bus_feeder_and_link` checks the names, not the flow.

**Fix.** Swap the two buses; the price per MW then counts at the input side, so divide by the efficiency. Offer the option for a link that delivers to the site's bus, else say that it does not apply.

**Test.** On a short site the option delivers and meets the target.
