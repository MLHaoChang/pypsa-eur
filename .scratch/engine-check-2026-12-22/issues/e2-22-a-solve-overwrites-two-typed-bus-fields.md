<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-22 A solve overwrites two bus fields that the user can type

Status: ready-for-agent
Rank: B
Size: S

**What.** Two fields of a bus can be typed and are replaced by the solver library at the next solve, without a word:

| Field | Its help says | Typed | After a solve |
|---|---|---|---|
| Sub-network | "Manual region label for the 'region' clustering mode: buses sharing it collapse to one node" | North | 0 |
| Control | "PQ, PV or Slack" for the AC power flow | PV | PQ, taken from the generators on the bus |

PyPSA writes both columns itself when it looks for the connected parts of the grid (`determine_network_topology`, `find_bus_controls`). After a solve, clustering by region no longer groups by the user's label. A typed control has no effect at any time: the generators' own control decides.

**Found with.** A probe that types into the 174 fields of the catalogue that a network of ten asset types can hold, then saves, copies, exports, imports and solves. The other 172 keep what was typed, except a generator's marginal cost, which is calculated from its parts as intended.

**Line.** `services/asset_schema/fields.py:645` and `:670`.

**Fix, proposed.** Keep the region label in a column of its own that the solver library does not know, and read that in the region mode. Show the bus control as a result of the generators on it, not as an input.

**Test.** Type a label on two buses, solve, cluster by region: the two are one node, the others are not.
