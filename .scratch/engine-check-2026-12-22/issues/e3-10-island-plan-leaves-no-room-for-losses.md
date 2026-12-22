<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# The island plan leaves no room for losses

Status: ready-for-agent
Rank: to be set by the coordinator
Area: E3, control design and dynamics

The hub solve's rows for the island's own events (`services/solver/island.py`, `_event_rows`) hold exactly the power an event takes. The solve has no losses inside the site. The campus study has them, so a plan that uses the row to its limit fails the frequency check.

Measured on `eh_microgrid` with the island rows on, every hour: 15 failing results, all E3. One battery charges at 6 MW and trips; the other can take exactly 6.0 MW, and the study finds no room left.

This holds for every project solved with island rows, not only for this template.

Wanted: a stated margin in those rows, on the safe side of the campus's losses, shown to the user as an assumption. Candidates of 2 % and 5 % are being measured on the template.
Lines: `services/solver/island.py`, `_event_rows` and the headroom rows of `_seamless_rows`.
