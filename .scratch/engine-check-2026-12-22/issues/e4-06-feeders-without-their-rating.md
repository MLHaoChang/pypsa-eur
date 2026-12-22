<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-06 — Two feeders count as a backup for each other even when one cannot carry the load

Status: ready-for-agent
Rank: A
Area: E4

Paths are under `pypsa-gui/backend/services/adequacy/`.

**What is wrong.** A must-stay-on bus counts as cut off only when every feeder is out. The feeders' MW is never read, nor whether the solve built them or they are switched off.

**Reproduction.** `repro/e4/e4_06_feeders.py`: the hub study's own certification, 10 MW critical load, outage rate 1 % per feeder, goal 3 h/yr.

| Feeders | Engine LOLE, EUE, verdict | Right (every feeder state) |
|---|---|---|
| 2 x 20 MW | 0.876 h, 8.76 MWh, pass | 0.876 h, 8.76 MWh |
| 2 x 6 MW | **0.876 h, 8.76 MWh, pass** | 174.3 h, 702.6 MWh |
| 20 MW, and an extendable one the solve left at 0 MW | **0.876 h, pass** | 87.6 h, 876 MWh |
| 20 MW, and one switched off | **0.876 h, pass** | 87.6 h, 876 MWh |

Second route for 2 x 6 MW: the solve with one feeder left sheds 4 MW; the app's own Monte Carlo with the feeders as units gives 175.9 h (171.3 to 180.5), 708 MWh.

**Who sees it.** The study's certified hours and verdict, the feeder rows, readiness. Shipped templates have one critical feeder each and are not hit; adding a second small one is the natural repair the page suggests.

**Line at fault.** `critical_feeders.py:349` (product of the rates only), `:132` `_delivers_into` (reads `p_nom` or the extendable flag, not the solved size), `:565` `pocket_terms`. `_supplied_buses` (`:112`) has the same unbuilt-unit fault.

**Fix.** Read each feeder at its solved, active, available MW x efficiency. Enumerate the feeder states against the pocket's load: hours when short, energy the missing part. For a sampled pocket pass the feeder MW to the Monte Carlo. More than about 12 feeders: say so.

**Test.** The table above.
