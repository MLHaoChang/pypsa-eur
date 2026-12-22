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

## Conditions of GK GridSpine (7), GO for a builder

They hold over the text above.

1. All links with the same text join the same two electrical buses, in either direction. Else the draft refuses by name.
2. Size: add the ratings per direction, then take the larger direction.
3. The one cable or transformer leads back to every link it stands for; readers of prices, outages and the open connection need all of them. A single link keeps today's form, byte-identical.
4. **Old projects.** Two links that join the same two buses in opposite directions without the field: the outage check of each reads "not judged" and says how to state it. Never a pass. This holds for projects and campus files saved before the change; "without the field nothing changes" does not apply to them.
5. The flow at the connection, the open-connection rule and `_open_tie_rating` count the group once. A changed field makes the campus draft out of date.

B and D in one PR. This issue goes first, then 23, 26 and the first part of 25.

## State

Part D started on `claude/one-connection-checks` @694b62021e093a603c112f4463475d97ce36e2a7, not reviewed. The campus file carries a list `pypsa_names` for a connection of several links; a single link keeps `pypsa_name` (condition 3). A fresh session goes on and rereads all five issues first.

If this work makes a bus without supply reachable before the switches builder's slice 2b, the fix goes in here: such a bus never passes the voltage check.
