<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-35 Every modelled week starts with full storage, also during an outage

Status: ready-for-agent (in progress)
Rank: A (hours short too low on a site with batteries)

1. The representative week repeats, and each repeat starts with full storage: an outage across a repeat gave 12 h instead of 20 h.
2. A week that starts while an outage is already running also begins with full batteries. Measured by the planning lead on one unit and one battery:

| Battery | h/yr today | With a run-in week |
|---|---|---|
| 4 h, repair 1,178.5 h | 17.8 | 18.1 |
| 4 h, repair 48 h | 21.1 | 22.8 |
| 24 h, repair 48 h | 12.0 | 15.1 |
| 120 h, repair 48 h | 0.44 | 1.95 |

One run-in serves both, see `.scratch/integrated-design/p2a-plan.md` on `claude/reliability-network-spec`.

**Done when:** both hand cases pass, and the nine templates are measured before and after.
