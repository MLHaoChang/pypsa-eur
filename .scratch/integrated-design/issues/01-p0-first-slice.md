<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01 P0: first slice, data centre

Status: ready-for-agent; in work, GO WITH CONDITIONS
Size: M, three PRs
Review: PR 1: GK A2, GK app, second pass. PR 2: also Security, GK GridSpine. PR 3: UX
Blocked by: PR 2: #3059, 31. PR 3: PR 2 and UX

**Goal:** One page shows goal, baseline, cheapest upgrade, grid checks and verdict for one design of the data centre, from existing engines.

**Files:** `services/integrated_design/contracts.py`, `store.py`, `flow.py` (new); PR 1 also `study_chain/record.py`, `basis.py`; no file that #3059 changes; PR 3: `frontend/src/pages/results/integrated/` (new).

## Conditions

1. Records: R1 to R12 in `../p0-contracts-review.md`.
2. Engine: GK A2's D1 to D13. App: GK app's points 1 to 6. Both in `p0-plan.md` on the package's branch.
3. Page: UX's 22 conditions in `p0-conditions.md` on the package's branch, section "UX (63), now UX (64)", with UX (65)'s additions: marks "Reliability goal reached" and "Not validated", the load flow sentence as first reason, "Not decided" when the range contains the goal or something is held back. Sets that break a project rule have no GO until UX has seen them drawn: own marker with a key, one muted line beside the answer only when such a set is cheaper, and the case where only such sets reach the goal. Order: contracts, records, store, readers; then flow, job, routes; then the page.
4. Every offered set is simulated. Offered: generators, batteries, a second site transformer (price assumed).
5. Draws: "20 times the draws" is withdrawn. GK A2 (9), GO with these conditions:
   - Five looks of 20,000 draws, fixed beforehand; only undecided sets go on; 0.5 % one-sided each. The chosen set is confirmed on about 320,000 fresh draws at one-sided 2.5 %. Still open: "not decided".
   - The exact share of a transformer or feeder as built (@e8eef065) is right only where nothing stands behind it: it cuts the mean at 0, and with a generator behind a rare feeder 300 seeds gave 0.42 on average for an exact 0.10 h/yr. Instead draw weeks with and without that outage as two groups, each with its exact probability. The grid connection needs the same since OUTAGE-DATA-4 (0.0362 failures a year, 509 h on average): 100,000 plain draws leave the data centre's one generator at 2.5 (2.0 to 3.0), not decided; with the rate raised 40 times it is 2.7 (2.6 to 2.8). That is a check only (GK A2): same repair times and draws, the run without the outage taken off first, divided by the ratio of the unavailabilities (36.97, not 40), and a second factor that agrees. The two groups stay the way for the product. **Issue 34 builds them once, for the certificate too; P0 uses them.**
   - Range: today's formula is too narrow with few shortfall draws. Use the gamma interval for weighted sums (Fay and Feuer 1997). Under 10 such draws, one event counts as the whole horizon for the upper end.
6. The island rule limits the search; the cheapest set without it is shown.
7. Always "Not validated": no load flow of the outage states.
8. Both transformers use the same sourced row for units above 10 MVA (OUTAGE-DATA-2).
9. **Switchgear faults stand on the upper end as a line of their own** (GK A2, 22 December; replaces "named as not counted"), until issue 07 has the real breakers; never both. Upper end only, never the mean.
   - **Boards:** every connection (breaker) of every board in series, existing units included, x 0.103 h/yr: bus fault one in 890 years, 87 h around the clock (0.098), plus a short circuit in a breaker, one in 1,000 years x 5.2 h with a spare (0.005). Sources: issue 07.
   - **Breakers that alone feed a load:** each 0.30 h/yr (library): one per load, and both breakers of a single feeder.
   - **Bad end (GK A2, 23 December):** the upper end takes 0.139 per connection, one bus fault in 650 years, the source's own bad end; 0.103 (890 years) stands beside it. The sums in the table below are at 0.103.
   - Counted from the network, not by name; follows the set. For a goal on critical load alone, only the boards and breakers in its path. Energy: each part x the load it takes out. Frequency: the failure rates added.
   - The line is shown as a sum, marked assumed, with "holds for repair around the clock; in normal working hours (430 h) no set would reach the goal" and, beside the result, how much of it is this line: "of 2.8 h/yr, 2.5 are assumed switchgear faults".
   - If the user entered a common cause "shared switchgear" that holds these units, the line is left out and the result says so.
   - Test cases: data centre with a second transformer: 10 connections on `dc_mv` plus one per added generator, 4 on `it_bus`. Microgrid: 9 on `island` plus one per diesel and one for a second feeder, 2 or 3 on `hospital`.

     | Set | Simulated upper end | Boards | Load breakers | Sum |
     |---|---|---|---|---|
     | Data centre, second transformer, 1 generator | 2.75 | 15 | 3 | 5.2, not decided |
     | Data centre, second transformer, 2 generators | 0.30 | 16 | 3 | 2.8, before condition 12 |
     | Microgrid, 1 diesel | 2.87 | 12 | 4 | 5.3, not decided |
     | Microgrid, 2 diesels | 2.53 | 13 | 4 | 5.1, not decided |
     | Microgrid, 1 diesel, second feeder | 0.91 | 14 | 2 | 2.95, before condition 12 |

10. The number of outages (`outage_frequency`) is defined in the records as issue 04, condition 5: an outage already running when the counted hours start is no event. P0 stores that figure only as "not judged".
11. **A unit that cannot supply in the run does not count as "without failure data":** zero availability in every step, or reachable only through such a link, tested from the network, not by name. In `Baseline.no_outage_data`, P0's second PR; test case the microgrid's sea cable and mainland supply. GK A2's limits:
    - Read from the size and the availability limits (static and series, both directions of a link), never from the dispatch: a unit that was only not used can still supply.
    - It holds for that run only. If another run closes the cable, cable and mainland supply count there and need data.
    - The result names the unit as "not in use in this run". A new size or step that gives it availability makes it count again; a test shows that.

12. **The other effects of known size come on top of condition 9** (VALIDATED-1), each a line of its own in `Index.sized`, on the upper end only, marked assumed. Values from `services/adequacy/bop.py`, worked out from the site's own network:
    - protection that trips without a fault: 0.05 a year x 2 h = 0.1 h/yr per source bus;
    - breaker that fails to open: sum of the branches' failure rates x 0.01 x 4 h (data centre about 0.015, microgrid 0.006 in the page's prototype; calculate it, do not copy it);
    - cooling, two of three units needed: 0.2 h/yr, only where the site has cooling behind which load stops.

    None of them is in condition 9: that one holds faults of the bus, a short circuit in a breaker and the breaker that alone feeds a load.

    **The upper end takes the bad end of every line** (GK A2, 23 December; `.scratch/assumed-ranges/other-lines.md` on `claude/assumed-range-templates` @c1dfd18f):

    | Line | Library value, stands beside | Bad end, decides |
    |---|---|---|
    | Board, per connection | 0.103 | 0.139 (one bus fault in 650 years) |
    | Breaker that alone feeds a load | 0.30 | **0.80** (1/210 a year x 168 h) |
    | Protection that trips without a fault, per source bus | 0.10 | **0.27** (1/15 a year x 4 h) |
    | Breaker or protection that fails to clear a fault | 1 % x 4 h | **6 % x 4 h** |
    | Cooling, two of three units needed | 0.20 | 0.20 |

    A breaker that opens without a fault is already in the 0.80 and is never added again. "Reached" names the 4 h of the fourth line as an assumption, and with the cooling line says: "A fault that stops all chillers at once is not counted; no published figure was found." Calculated with them, h/yr:

    | Set | Upper end | For comparison: only the board at its bad end |
    |---|---|---|
    | Data centre, second transformer, 1 / 2 / 3 / 4 generators | 7.8 / 5.48 / 5.38 / 5.51 | 6.0 / 3.74 / 3.64 / 3.77 |
    | Microgrid, one feeder, 1 / 2 diesels | 8.0 / 7.8 | 5.8 / 5.6 |
    | Microgrid, second feeder, 1 / 2 diesels | 4.76 / 4.49 | 3.56 / 3.29 |

    Diesels and generators always start here, so the microgrid's rows are too low: with start failures at their bad end, second feeder and 1 diesel is 5.93 instead of 4.76, still without diesels failing together while running (issue 37).

    All "not decided". The page names the switchgear line and the remedy, a board in two sections with a coupler, not more units.

## Tests, each with a mutant that fails it

- The search equals brute force.
- At most 5 % of 300 seeds decide wrongly on a small fleet with a known answer.
- The exact share: a generator behind the feeder gives u x q; a battery behind it against the exact chain; two feeders.
- 300 seeds: the true value lies above the range in about 2.5 % and below it in about 2.5 %, also with only some ten shortfall draws.
- Stores behind the feeder that start empty when its outage is already under way: measures what the full start of every week gives away.
- Changing any input marks the result out of date, failure rate and repair time included.
- A project with only a design run looks to the eight study stages as if nothing were stored.

## Templates (ALL-TEMPLATES-1)

The PR carries this table with *works* (test), *does not apply* (reason) or *missing* (issue).

| Template | Expected here |
|---|---|
| Data centre | **works end to end** |
| Data centre, staged | refused by name; 15 |
| Microgrid | Records hold an example; 17 |
| Microgrid, staged | Records hold an example; run later, see 17 to 21 |
| Hybrid plant | Records hold an example; run later, see 17 to 21 |
| Hydrogen | Records hold an example; run later, see 17 to 21 |
| Hydrogen, staged | Records hold an example; run later, see 17 to 21 |
| Ammonia, staged | Records hold an example; run later, see 17 to 21 |
| Concentrator, staged | Records hold an example; run later, see 17 to 21 |
