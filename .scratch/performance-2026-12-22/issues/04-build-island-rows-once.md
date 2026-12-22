# Build the island LP rows without repeated merges

Status: needs-triage
Type: task

`add_island_rows` (`pypsa-gui/backend/services/solver/island.py:686`) builds each constraint by adding terms one at a time, and each addition merges everything so far. It also takes the same variable slices again for each row (`_row`, `p_store`, `headroom_up`).

## Measured on the staged microgrid

- The function takes 11.3 of 20.6 s in a sampled solve and 52.5 of 91 s in a sampled study.
- Collecting a row's terms and merging once, and reusing slices, takes the solve from 19.0 to 13.5 s.
- Inside the study, row building fell from 41.6 s to 20.1 and 22.5 s.
- The LP matrix hash was identical.
- The staged data centre gains almost nothing here, because it builds few of these rows.

## Done when

- The LP matrix, objective and dispatch are identical on every template that has island rows.
- A test pins that equality.

Size: M. Risk: low. Trial patch: `scripts/apprun/patches.py`, `rows`. Engine code, so the plan goes to the gatekeeper first.

Source: `.scratch/performance-2026-12-22/README.md`.
