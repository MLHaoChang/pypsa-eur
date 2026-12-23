# The two microgrid templates fail their own island frequency check

Status: done

Since only running gensets count off the grid (#3124, OFFGRID-DIESEL-1), results of the shipped templates fail. They passed before because standing diesels were counted. The check judged only the critical hours then (4 failing results); since E3-09 it judges every hour:

| Template | Fails | What the check says would help |
|---|---|---|
| `eh_microgrid` | 16 of 168 hours: the loss of a battery (E3) in 14, the load step (E2) in 4 | `DIESEL_1` at 0.9 MW in 6 hours; in 10 no single genset |
| `eh_microgrid_staged` | 37 of 504 hours: the PV loss (E5) in all of them | `DIESEL_1` at 0.9 MW in 32 hours; in 5 no single genset |

The figures are for the sizes since 2026-12-23, when the sizing took over the real rate (#3116). At the critical hours alone `eh_microgrid_staged` has no failing result.

Causes, read and measured:

- `eh_microgrid` ships with `island_constraints` false, so its solve holds none of the island's events. All diesels stand still in the failing hours.
- `eh_microgrid_staged` holds them, but its rows for E2, E3 and E5 (`services/solver/island.py`, `_event_rows`) hold power only. The settled frequency (`Island-qss-*`) and the RoCoF rows cover the islanding step alone. The PV loss settles more than 1 Hz off (up to 1.20 Hz), 1 Hz is allowed.

Wanted (MG-TEMPLATE-FAIL-1): the cheapest change per template that passes every island hour found by the app's own solve. Candidates: turn the island rows on in `eh_microgrid`; hold the settled frequency and the RoCoF of the events in the solve, or let the settings search tune the batteries, in `eh_microgrid_staged`. `linearised_uc` alone does not help: no effect with the rows off, and 6 failing results instead of 1 in the staged one.

Done when `FAILS` in `pypsa-gui/backend/tests/test_microgrid_island_frequency.py` is empty and the test says "passes" again, the "currently fails" notes of both templates and the release note are gone, and the PR shows cost before and after. The owner sees the change in cost before it merges.

## Done (MG-REPAIR-1, RESERVE-TIME-1, with E3-10)

Both plans hold 0.025 MW for losses and 60 s of each battery's rating. `eh_microgrid` plans with the island limits on; the batteries of `eh_microgrid_staged` have 1.5 % droop and tau_f 0.316 s (were 2 % and 0.3 s). Every hour judged, with the stored energy counted (#3212), on the sizes of #3116:

| Template | Failing hours before | after | Solve's cost before | after | NPV before | after |
|---|---|---|---|---|---|---|
| `eh_microgrid` | 56 of 168 | 0 | 3,363,291 | 3,574,237 (+6.27 %) | 3.03 M, 12.8 % | 1.51 M, 10.7 % |
| `eh_microgrid_staged` | 316 of 504 | 0 | 33,953,133 | 34,136,591 (+0.54 %) | 37.56 M, 23.6 % | 38.17 M, 23.7 % |

The staged NPV rises although the solve costs more: the comparison (today's island) is the same, but the batteries' replacements fall in other years, which the solve does not see.

What each part does in `eh_microgrid`: with the limits on and the defaults only (1 % of the largest load for losses, the time the check asks at first, 20 s) one hour still fails, at 3,585,569, and the campus study says "a battery must last 40 s, the plan held 20 s: enter 40 s".
