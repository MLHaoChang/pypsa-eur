<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-57 A staged plan is judged on one reliability diagram: highest load of any period, everything ever built

Status: ready-for-agent (session_01G7qCumu8HVeYLgwxhyGRNU), after #3344 and #3353
Rank: A (GK A2, 2026-12-24)
Found by: GK A2 and the builder of E4-55, 2026-12-24

The study chain, the contingency dispatch, the re-planning loop and the exchange files take one diagram for the whole plan. It sets the highest load of any period against every unit the plan ever builds. Too good where a unit retires before the load peaks: the diagram counts a unit that is no longer there. Too strict where an early period with little load is judged at the last one's peak.

**Do:** one diagram per period, from that period's load and the units in service then. The worst period decides, all are listed (STAGED-OUTAGE-1). The re-planning loop tightens the period that fails. The exchange files carry each period with its name. One helper for all four readers, the one of #3353 if it fits.

**Until then (#3353):** a goal judged on the one diagram reads "not decided" and names the units.

**Test:** a unit that retires before the load peaks (by hand); a plan whose worst period is the first; one period as today; the five staged templates before and after. Engine revision: number from the merge lead.
