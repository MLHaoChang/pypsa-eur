# The two microgrid templates fail their own island frequency check

Status: ready-for-agent

Since only running gensets count off the grid (#3124, OFFGRID-DIESEL-1), results of the shipped templates fail. They passed before because standing diesels were counted. The check judged only the critical hours then (4 failing results); since E3-09 it judges every hour, and since E3-02 a battery counts only with its stored energy:

| Template | Fails | What the check says would help |
|---|---|---|
| `eh_microgrid` | 70 of 168 hours: the loss of a battery (E3) in 53, the load step (E2) in 33, the PV loss (E5) in 31 | `DIESEL_1` at 0.9 MW in 20 hours; in 50 no single genset |
| `eh_microgrid_staged` | 399 of 504 hours: the loss of a unit (E3) in 311, the load step (E2) in 298, the PV loss (E5) in 221 | `DIESEL_1` at 0.9 MW in 61 hours; in 338 no single genset |

The figures are for the sizes since the sizing pays for battery wear (#3213). At the critical hours alone all 10 hours fail in `eh_microgrid` and 28 of 34 in `eh_microgrid_staged`. A battery is empty or full in 55 and 249 of the failing hours. The staged solve holds power for each event but no energy; with E3-10, which holds the energy as well, 36 of its hours fail.

Which hours the diesels of `eh_microgrid` stand still is a tie in the solve: other hours cost the same (3,470,746), so the pinned hours are one of several equal answers, and only the repair below ends that. If they move: run the solve twice, compare sizes, energy and cost with the hours before, and change the pin only when the cost of both is the same or the new cost is explained.

Causes, read and measured:

- `eh_microgrid` ships with `island_constraints` false, so its solve holds none of the island's events. All diesels stand still in the failing hours.
- `eh_microgrid_staged` holds them, but its rows for E2, E3 and E5 (`services/solver/island.py`, `_event_rows`) hold power only. The settled frequency (`Island-qss-*`) and the RoCoF rows cover the islanding step alone. The PV loss settles more than 1 Hz off (up to 1.98 Hz), 1 Hz is allowed.

Wanted (MG-TEMPLATE-FAIL-1): the cheapest change per template that passes every island hour found by the app's own solve. Candidates: turn the island rows on in `eh_microgrid`; hold the settled frequency and the RoCoF of the events in the solve, or let the settings search tune the batteries, in `eh_microgrid_staged`. `linearised_uc` alone does not help: no effect with the rows off, and 6 failing results instead of 1 in the staged one.

Done when `FAILS` in `pypsa-gui/backend/tests/test_microgrid_island_frequency.py` is empty and the test says "passes" again, the "currently fails" notes of both templates and the release note are gone, and the PR shows cost before and after. The owner sees the change in cost before it merges.
