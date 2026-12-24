# The two microgrid templates fail their own island frequency check

Status: ready-for-agent

Since only running gensets count off the grid (#3124, OFFGRID-DIESEL-1), results of the shipped templates fail. They passed before because standing diesels were counted. The check judged only the critical hours then (4 failing results). Since E3-09 it judges every hour, and since E3-02 a battery counts only with its stored energy:

| Template | Fails | Empty or full battery |
|---|---|---|
| `eh_microgrid` | 70 of 168 hours: the loss of a battery (E3) in 53, the load step (E2) in 33, the PV loss (E5) in 31 | in 55 hours |
| `eh_microgrid_staged` | 36 of 504 hours: the PV loss (E5) in 28, the load step (E2) in 6, the loss of a battery (E3) in 4 | in 15 hours |

The figures are for the sizes since the sizing pays for battery wear (#3213). With E3-10 the staged solve also holds the site's losses and each battery's energy, which `eh_microgrid` does not: its island rows are off.

Since 2026-12-24 a battery gives only what it has stored (E3-02) and the sizing pays for battery wear (#3213): 21 results in all 10 hours fail in `eh_microgrid`, 64 results in 28 of 34 hours in `eh_microgrid_staged` (18 and 59 before the wear). `DIESEL_1` at 0.9 MW is enough at hours 45 and 69 of the first, and at hour 89 of 2027 and hour 78 of 2030 of the second; elsewhere no single genset is. In most of these hours at least one battery is empty.

Causes, read and measured:

- `eh_microgrid` ships with `island_constraints` false, so its solve holds none of the island's events. All diesels stand still in the failing hours.
- `eh_microgrid_staged` holds them, but its rows for E2, E3 and E5 (`services/solver/island.py`, `_event_rows`) hold power only. The settled frequency (`Island-qss-*`) and the RoCoF rows cover the islanding step alone. The PV loss settles more than 1 Hz off (up to 1.79 Hz), 1 Hz is allowed.

Wanted (MG-TEMPLATE-FAIL-1): the cheapest change per template that passes every island hour found by the app's own solve. Candidates: turn the island rows on in `eh_microgrid`; hold the settled frequency and the RoCoF of the events in the solve, or let the settings search tune the batteries, in `eh_microgrid_staged`. `linearised_uc` alone does not help: no effect with the rows off, and 6 failing results instead of 1 in the staged one.

Done when `FAILS` in `pypsa-gui/backend/tests/test_microgrid_island_frequency.py` is empty and the test says "passes" again, the "currently fails" notes of both templates and the release note are gone, and the PR shows cost before and after. The owner sees the change in cost before it merges.
