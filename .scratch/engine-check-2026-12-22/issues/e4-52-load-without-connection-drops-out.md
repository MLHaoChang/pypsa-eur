<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# E4-52 A load without any connection drops out of the certification

Status: ready-for-agent
Rank: A (GK A2)
Found by: the builder of E4-38 (session_01G7qCumALoLRn49Kis2Nu95), 2026-12-24; older than E4-38

A load on a bus that no branch joins to the hub is taken for the grid side of an energy hub, so the certification leaves it out. A site with such a load can pass although the load never has supply. Where: the hub-side selection in services/adequacy (link_supply / eh_stages).

**Do:** a load that belongs to the site and has no connection counts as short in every hour, or the study refuses and names it. Say for each of the nine templates whether a figure changes. Check the open PRs for the same fault first.

None of the nine templates has such a load (builder, 2026-12-24). GK A2: count it as short in every hour and name it in the result; "grid side" may only be what a connection of the hub leads to.
