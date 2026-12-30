<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# The island plan leaves no room for losses

Status: ready-for-agent; partly done (#3261), checked 2026-12-30; left: The plan sets aside an assumed 1 % of the largest load for site losses instead of taking the losses the study finds and solving again by itself; the user must type the figure in and solve again.
Rank: A
Area: E3, control design and dynamics

The hub solve's rows for the island's own events (`services/solver/island.py`, `_event_rows`) hold exactly the power an event takes. The solve has no losses inside the site. The campus study has them, so a plan that uses the row to its limit fails the frequency check.

Measured on `eh_microgrid` with the island rows on, every hour: 15 failing results, all E3. One battery charges at 6 MW and trips; the other can take exactly 6.0 MW, and the study finds no room left.

This holds for every project solved with island rows, not only for this template.

Wanted: a stated margin in those rows, on the safe side of the campus's losses, shown to the user as an assumption. Candidates of 2 % and 5 % are being measured on the template.
Lines: `services/solver/island.py`, `_event_rows` and the headroom rows of `_seamless_rows`.

## Stored energy (added 2026-12-22)

The rows also count a battery that is empty or full. With the frequency check corrected for this (E3-02), the plan with a 2 % margin fails 38 results in 24 hours (`eh_microgrid`) and 370 in 191 hours (`eh_microgrid_staged`): in those hours the battery that should hold the island has no energy left, or no room.

Basis, from the units' own data instead of a flat share:

- Losses: the island load flow's losses in the worst hour (0.025 MW here), added in MW to the rows of the island's events in both directions, up and down; repeat the solve until the figure settles. Both directions, because the plan and the load flow differ either way: up to 0.025 MW more to supply in `eh_microgrid_staged`, up to 0.010 MW more to absorb in `eh_microgrid`. Held upwards only, the 15 trips of a charging battery still fail.
- Energy: at the end of every hour, each grid-forming battery holds its rated power for the time the gensets need to take over (`start_s` + `sync_s` + 1 / `ramp_pu_per_s`: 20 s here), above its own minimum, and has room for the same below its maximum.

## Which reserve time (measured 2026-12-23)

Trial build of both rows, judged at every hour by the frequency check that follows an event until it settles and counts the battery's energy (branch `claude/island-dead-bus-start`, 0152ecd187):

| Reserve time | `eh_microgrid`: failing hours of 168 | Cost | `eh_microgrid_staged`: failing hours of 504 | Cost |
|---|---|---|---|---|
| 20 s | 1 | +5.43 % | 15 | +0.19 % |
| 60 s | 0 | +5.43 % | 0 | +0.54 % |
| 120 s | 0 | +5.43 % | 0 | +1.06 % |
| 300 s | 0 | +5.43 % | 0 | +2.72 % |
| 600 s | 0 | +5.43 % | 0 | +5.57 % |

So the gensets' start alone (20 s) is too short. The reserve time is one input with a default. Proposed default, the owner decides: the longer of the time the check follows an event and the gensets' start plus synchronising, from one function that the solve and the check share.

The reserve time is also how long the first battery lasts in the worst hour. The screen states that time and what must have started by then.
