# The two microgrid templates fail their own island frequency check

Status: done

Since only running gensets count off the grid (#3124, OFFGRID-DIESEL-1), results of the shipped templates fail. They passed before because standing diesels were counted. The check judged only the critical hours then (4 failing results); since E3-09 it judges every hour, and since E3-02 a battery counts only with its stored energy:

| Template | Fails | Empty or full battery |
|---|---|---|
| `eh_microgrid` | 66 of 168 hours: the loss of a battery (E3) in 51, the load step (E2) in 36, the PV loss (E5) in 24 | `DIESEL_1` at 0.9 MW in 14 hours; in 52 no single genset |
| `eh_microgrid_staged` | 39 of 504 hours: the PV loss (E5) in 30, the loss of a unit (E3) in 6, the load step (E2) in 5 | `DIESEL_1` at 0.9 MW in 29 hours; in 10 no single genset |

The figures are for the sizes since the sizing pays for battery wear (#3213), with HiGHS 1.16.1. With 1.14.0, at the same cost and sizes, 70 and 36 hours failed. With E3-10 the staged solve also holds the site's losses and each battery's energy, which `eh_microgrid` does not: its island rows are off. In 60 of the 66 hours of `eh_microgrid` a battery is empty or full. In the staged example none starts an hour so; in 16 hours one runs empty or full during the event. Without E3-10, 399 hours of the staged example fail, and in 396 of them a battery is empty or full.

Which hours the diesels of `eh_microgrid` stand still is a tie in the solve: other hours cost the same (3,470,746), so the pinned hours are one of several equal answers, and only the repair below ends that. If they move: run the solve twice, compare sizes, energy and cost with the hours before, and change the pin only when the cost of both is the same or the new cost is explained.

Causes, read and measured:

- `eh_microgrid` ships with `island_constraints` false, so its solve holds none of the island's events. All diesels stand still in the failing hours.
- `eh_microgrid_staged` holds them, but its rows for E2, E3 and E5 (`services/solver/island.py`, `_event_rows`) hold power only. The settled frequency (`Island-qss-*`) and the RoCoF rows cover the islanding step alone. The PV loss settles more than 1 Hz off (up to 1.79 Hz), 1 Hz is allowed.

Wanted (MG-TEMPLATE-FAIL-1): the cheapest change per template that passes every island hour found by the app's own solve. Candidates: turn the island rows on in `eh_microgrid`; hold the settled frequency and the RoCoF of the events in the solve, or let the settings search tune the batteries, in `eh_microgrid_staged`. `linearised_uc` alone does not help: no effect with the rows off, and 6 failing results instead of 1 in the staged one.

Done when `FAILS` in `pypsa-gui/backend/tests/test_microgrid_island_frequency.py` is empty and the test says "passes" again, the "currently fails" notes of both templates and the release note are gone, and the PR shows cost before and after. The owner sees the change in cost before it merges.

## Done (MG-REPAIR-1, RESERVE-TIME-1, on E3-10 and E4-19)

Both plans hold 0.025 MW for losses and 60 s of each battery's rating. `eh_microgrid` plans with the island limits on; the batteries of `eh_microgrid_staged` have 1.5 % droop and tau_f 0.316 s (were 2 % and 0.3 s). Measured 2026-12-28, every hour judged, sized with battery wear:

| Template | Failing hours before | after | Solve's cost before | after | NPV before tax, IRR before | after |
|---|---|---|---|---|---|---|
| `eh_microgrid` | 70 of 168 | 0 | 3,470,746 | 3,642,289 (+4.9 %) | 4.01 M, 14.2 % | 2.26 M, 12.0 % |
| `eh_microgrid_staged` | 36 of 504 | 0 | 38,395,785 | 38,462,236 (+0.17 %) | 40.46 M, 21.6 % | 40.37 M, 21.5 % |

Measured with HiGHS 1.14.0. With 1.16.1, 66 and 39 hours failed before the repair, at the same cost and sizes, and none fails after it.

What the failing hours had in common: no diesel ran in 68 of the 70 and 35 of the 36. In `eh_microgrid` a battery started 64 of them empty or full. In `eh_microgrid_staged` 32 were hours with sun; the loss of the PV failed in 28. The critical hours alone show 10 of the 70 and 2 of the 36, which is why every hour is judged.

The repaired `eh_microgrid` passes narrowly: its largest settled deviation is 0.996 Hz against 1 Hz, and 14 hours are within 2 % of the limit. `eh_microgrid_staged` reaches 0.945 Hz.
