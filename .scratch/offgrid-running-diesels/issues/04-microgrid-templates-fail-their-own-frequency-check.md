# The two microgrid templates fail their own island frequency check

Status: ready-for-agent

Since only running gensets count off the grid (#3124, OFFGRID-DIESEL-1), four results of the shipped templates fail. They passed before because standing diesels were counted.

| Template | Fails | What the check says would help |
|---|---|---|
| `eh_microgrid` | load step (E2) at hours 68, 141, 165; unit trip (E3) at hour 68 | `DIESEL_1` at 0.9 MW for 141 and 165; at 68 no single genset |
| `eh_microgrid_staged` | PV loss (E5) at hour 157 | `DIESEL_1` at 0.9 MW |

Cause: the hub solve's event rows (`services/solver/island.py`, `_event_rows`) credit every genset flagged `spinning`, whether it runs or not (see also issue 01).

Wanted (MG-TEMPLATE-FAIL-1): the cheapest change per template that passes every island hour, hour 68 included, found by the app's own solve. First candidate: `linearised_uc` in both island settings, so the solve decides which fixed diesels run and credits only those.

Done when `FAILS` in `pypsa-gui/backend/tests/test_microgrid_island_frequency.py` is empty and the test says "passes" again, the "currently fails" notes of both templates and the release note are gone, and the PR shows cost before and after. The owner sees the change in cost before it merges.
