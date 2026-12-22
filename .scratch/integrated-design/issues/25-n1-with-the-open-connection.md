<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 25 Microgrid: the outage check closes the normally open connection

Status: in work, session_01G7qCukiEg33y76CAWoBQri, first part, after 23 and 26
Size: S
Review: GK GridSpine, second pass
Blocked by: P3 (`../../reliability-network/issues/02`) for the island part
Found by GK GridSpine (7), 22 December 2026, master 05ac647bcb3a6a3323a5d8cd3b23f4e810d82055; it ran the case, I did not.

The outage check (N-1) of the microgrid runs with the sea cable closed, though it is normally open. Two of its four fails are the loss of that cable.

- First, now: with the connection normally open, the check says "not judged: the outage check does not run on the island load flow yet". Never a pass or a fail from the closed state.
- Then, with P3: the check runs on the island load flow, with the units that form the island.

**Tests:** connection open and closed give different checks; the closed case is as today.

The PR carries the table of all nine templates, before and after.

## Conditions of GK GridSpine (7), GO for a builder

"Not judged" covers the whole outage check, unit outages included; they were calculated with the cable closed too.
