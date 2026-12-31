<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# The start from a dead bus picks up the last year's load in every year

Status: ready-for-human; partly done (#3215), checked 2026-12-30; left: The requested test of a two-year campus whose first year is far below the list is missing.
Rank: A
Area: E3, control design and dynamics

The staged data centre fails the start from a dead bus (E4) in all 504 hours. The plant can do it in every hour; the check cannot tell. Three faults in the check, all in `gridspine/static/frequency.py`:

1. **It picks up the whole block list, not the hour's load.** `pickup_blocks` is one list for the project, 22 x 2.5 MW = 55 MW, sized for the peak of the last year. The critical load peaks at 17.0 MW in 2027, 34.1 MW in 2030 and 51.1 MW in 2035; the gensets left at N-1 carry 33.3, 33.5 and 50.3 MW.
2. **Between two blocks it books too much power on the gensets.** `_e4_pickup` adds each genset's output at the settling instant, where the frequency still swings back, instead of the block's own megawatts. After 30 MW of load the gensets carry 31.4 MW, after 55 MW (the single-year data centre) 57.6 MW, so a start fails before the gensets are full.
3. **It leaves out the battery that the design counts on.** In 9 hours of 2030 and 9 of 2035 the critical load is up to 0.57 and 0.85 MW above the gensets at N-1. The solve covers that with a grid-forming battery (`ride_through_storage`), which is full at each of these hours; E4 counts gensets only.

| Failing hours | 2027 | 2030 | 2035 | All |
|---|---|---|---|---|
| Today | 168 | 168 | 168 | 504 |
| 1 repaired | 0 | 56 | 69 | 125 |
| 1 and 2 | 0 | 9 | 9 | 18 |
| 1, 2 and 3 | 0 | 0 | 0 | 0 |

The single-year data centre passes because its gensets at N-1 (66.7 MW) exceed the whole list (55 MW), so none of the three matters there.

Not the cause: the load is picked up in steps, and the UPS ride-through is counted (it lasts 627 s after its discharge loss, 600 s are needed). All gensets left are synchronised before the first block, one after the other.

Fix: pick up the hour's critical load in the order of the list, the last block cut to what is left; book each block at its own megawatts; let the ride-through batteries that can form a grid take part, with the energy they hold (E3-02). Tests: a two-year campus whose first year is far below the list; the sum of the dispatch after n blocks equals n blocks; an hour just above the gensets passes with a charged battery and fails with an empty one.

## Built

Failing hours of the staged data centre with the code, on the saved results of the template (24 h ride-through): 0 in 2027, 2030 and 2035, 504 before. In 18 of the hours the start leans on the ride-through battery; in the 2030 hour with the highest load, generators and battery are exactly enough.

Left open: the solve's own UPS row asks for `bridge_s` alone. This check asks for the later of `bridge_s` and the start with one synchronising after the other plus the pickup, so it is the stricter of the two. A design can pass the solve and fail here; the failing row says which of the two times decides.
