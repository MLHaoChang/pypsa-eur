# The two microgrid templates fail their own island frequency check

Status: ready-for-agent

Since only running gensets count off the grid (#3124, OFFGRID-DIESEL-1), four results of the shipped templates fail. They passed before because standing diesels were counted.

| Template | Fails | What the check says would help |
|---|---|---|
| `eh_microgrid` | load step (E2) at hours 68, 141, 165; unit trip (E3) at hour 68 | `DIESEL_1` at 0.9 MW for 141 and 165; at 68 no single genset |
| `eh_microgrid_staged` | PV loss (E5) at hour 157 | `DIESEL_1` at 0.9 MW |

Since 2026-12-23 `eh_microgrid_staged` has no failing result at the hours checked: the sizing uses the real rate (#3116), which gives other battery sizes. The cause below remains, and a check of every hour can still find failing ones.

Since the batteries are charged for their wear (#3213) `eh_microgrid` fails at other hours: E2 and E3 at 45 and 69 instead of the hours in the table; `DIESEL_1` at 0.9 MW makes both pass. Sizes and the energy of diesels, PV and wind are unchanged; the new battery discharges less and the existing one more. Which hours the diesels stand still is a tie in the solve: forcing the earlier hours costs the same (3,470,746) and fails at 68, 141 and 165 again. So the pinned hours are one of several equal answers, and only the repair below ends that. If they move again: run the solve twice, compare sizes, energy and cost with the hours before, and change the pin only when the cost of both is the same or the new cost is explained.

Since 2026-12-24 a battery gives only what it has stored (E3-02) and the sizing pays for battery wear (#3213): 21 results in all 10 hours fail in `eh_microgrid`, 64 results in 28 of 34 hours in `eh_microgrid_staged` (18 and 59 before the wear). `DIESEL_1` at 0.9 MW is enough at hours 45 and 69 of the first, and at hour 89 of 2027 and hour 78 of 2030 of the second; elsewhere no single genset is. In most of these hours at least one battery is empty.

Causes, read and measured:

- `eh_microgrid` ships with `island_constraints` false, so its solve holds none of the island's events. All diesels stand still in the three hours.
- `eh_microgrid_staged` holds them, but its rows for E2, E3 and E5 (`services/solver/island.py`, `_event_rows`) hold power only. The settled frequency (`Island-qss-*`) and the RoCoF rows cover the islanding step alone. At hour 157 of the earlier sizes the PV loss settled 1.03 Hz off, 1 Hz is allowed.

Wanted (MG-TEMPLATE-FAIL-1): the cheapest change per template that passes every island hour, hour 68 included, found by the app's own solve. Candidates: turn the island rows on in `eh_microgrid`; hold the settled frequency and the RoCoF of the events in the solve, or let the settings search tune the batteries, in `eh_microgrid_staged`. `linearised_uc` alone does not help: no effect with the rows off, and 6 failing results instead of 1 in the staged one.

Done when `FAILS` in `pypsa-gui/backend/tests/test_microgrid_island_frequency.py` is empty and the test says "passes" again, the "currently fails" notes of both templates and the release note are gone, and the PR shows cost before and after. The owner sees the change in cost before it merges.
