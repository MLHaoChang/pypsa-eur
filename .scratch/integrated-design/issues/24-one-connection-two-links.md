<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 24 Hybrid plant: one connection drawn as two, and no checks without a load

Status: ready-for-agent
Size: S
Review: GK GridSpine, second pass
Blocked by: - (tell package G about the field)
Found by GK GridSpine (7), 22 December 2026, master 05ac647bcb3a6a3323a5d8cd3b23f4e810d82055; it ran the case, I did not.

**D. One physical connection becomes two parallel cables,** GRID_IMPORT and GRID_EXPORT. Losing one then "passes" because the other carries the flow; in truth every one of them cuts the plant off.

- New field on the link, `physical_connection`: links with the same text are one connection. The hybrid plant's template sets it. `site_facts.py` reads the same field.
- The campus draft makes one cable or transformer of them, sized for the larger flow, not one half each.
- The outage simulation will read it too (issue 16); not here.
- Without the field nothing changes, byte-identical.

**B. A site without a load gets no strength and no outage check:** "loads table has no rows for hour ...". `_apply_loads` and `check_net_carries_hour` in `gridspine/static/loadflow.py`.

- An empty table is allowed only when the network has no load at all. Every other gap stays refused.

**D goes in before B or in the same PR.** B alone turns an error into a false pass.

**Tests:** the plant's connection out: cut off, never a pass. A network with a load and an empty table is still refused. A project saved before the change, without the field.

The PR carries the table of all nine templates, before and after.
