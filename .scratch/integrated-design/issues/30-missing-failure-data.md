<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 30 Published failure data where the templates have none

Status: ready-for-agent: the table waits for nothing, values go into the templates after OUTAGE-DATA-3, builder session_01G7qCujivZVhezLxTxntsGc; data first, no product code
Size: M
Review: GK A2; the owner chooses where published values differ
Blocked by: - (same files as OUTAGE-DATA-2 and -3 for the values themselves)

**Goal:** A table of published failure rates and repair times, so that the hybrid plant and concentrate can be judged at all.

**Why (2):** a missing failure rate refuses "Validated" (VALIDATED-1), however small the unit.

**Why:** a site whose main producers have no failure data stays "not decided" (issue 16, T3). Which figures lack a source: `.scratch/template-outage-data/issues/01-failure-figures-in-the-templates.md` on `claude/sourced-outage-data`.

1. **No data today:** wind turbines, PV (inverter block, not the whole park; the data centre's rooftop solar of 4 MW and the microgrid's PV too), ammonia synthesis, crushers, mills, flotation, stores and tanks.
2. **Data without a source:** gensets (3 %, 24 h), diesels (5 %, 48 h), electrolysers (4 %, 48 h), fuel cells (5 %, 36 h), batteries (2 %, 24 h).
3. Per value: document, table or page, what was measured, unit it holds for, failures a year and hours to repair apart from planned stops, and whether it is per machine or per site.
4. Published values that differ by more than a factor of two: both, with the result each gives on the template.
5. **Machines and stores without published failure data: a low and a high value (ASSUMED-RANGE-1).** Confirmed by the owner on 23 December. Built in #3211; values for every template machine: `.scratch/assumed-ranges/template-table.md` on `claude/assumed-range-templates`, no template uses one yet.
   - Allowed only if each end rests on a cited published figure for a comparable machine class (a design target for the good end only), with the reason why it is comparable. Marked "assumed", editable by the user. Without such a figure the unit stays missing and the result "not decided".
   - Failure rate and repair time each have their own ends. All bad ends run together across the machines, and all good ends.
   - Planned stops stay separate. A plant's design availability only checks the bad end.
   - The ends are fixed and committed before any template's result with them is seen.
   - "Reached" shows "rests on assumed failure data for ..." beside it, not only "Validated".
   - The ends disagree: "not decided", naming the machine that decides.
   - GK A2 chooses the ends and may widen them, never invents one.
   - **GK A2's conditions (22 December):**
     - Bad means bad for that goal. A mill, crusher or electrolyser that fails uses less power: for a goal on electricity its bad end is "always running", for the yearly amount the high failure rate with the long repair.
     - Bad end: highest rate with the longest repair, each from its own source; good end the reverse. The range covers hours, energy and yearly amount, not the number of outages.
     - A design target may be a good end only. The bad end needs figures observed in operation; without them the unit stays without data.
     - Per candidate: source with page, machine and size, number of machines and years observed, whether planned stops are in it, whether the repair time holds waiting for parts.
     - All-bad against all-good is a true bracket without a battery or with one; with several of the same power, energy and efficiency it is tested (36,000 random cases), not proven. With several different ones, also run each machine flipped alone (all bad with this one good, all good with this one bad), same seeds. The range takes the lowest and highest of all runs, decided only if all agree, and the result says "checked by these runs, not proven".
     - Whenever the two ends disagree, on every site, run the flips to find the deciding machine. Name it only if its flip alone changes the answer, else "several together".
6. On-site fuel store with its transfer pumps: the library's 0.05 a year and 24 h are judgement; on the microgrid they take 0.46 of the 3 h/yr.

7. **Done, 23 December:** `.scratch/assumed-ranges/other-lines.md` on `claude/assumed-range-templates` @c1dfd18f, chosen by GK A2; values in issue 01, condition 12. Open: code, and the note at the row in `bop.py`. The task was: **bad ends for the other assumed lines** ("certify only if proven"). They have one value each today: breaker that alone feeds a load 0.30 h/yr, cooling 0.20, protection that trips without a fault 0.10, breaker that fails to open. For each a published bad end with page, chosen before any result; until then "reached" names them as assumed. Also look up in IEEE 493 whether the breaker row counts breakers that open without a fault, and write it at the row in `bop.py`: such an opening is never added once more per load breaker.

8. **Sources found, 23 December:** `.scratch/assumed-ranges/gensets.md` on `claude/assumed-range-templates`, 0.2 to 12.3 % out of service; GK A2 chose 12.31 % x 478 h as the bad end. What follows for the designs: issue 38. The task was: **Diesels and gensets: a source instead of the typed value.** It alone keeps the microgrid's best design at "not decided" (issue 37: 2.73 at the typed 5 %, 3.09 at 6 %). Published values exist (Bollen 93-E-276, pp. 71 and 75; US Army TM 5-698-5; NRC and INL), found by `.scratch/assumed-ranges/template-table.md` on `claude/assumed-range-templates`. Wanted: rate and hours of failures while running, failures to start per demand, and the share of several failing together, kept apart so that nothing counts twice; standby and continuous duty apart; bad end by the rule of point 7, chosen before any result. Review: GK A2.

9. **A bad end for the grid connection,** by the rule of point 7. Today 0.0362 a year x 509.2 h = 18.4 h/yr is the published average. It decides the data centre: at twice that, its cheapest design goes from 2.0 to 2.96 (issue 38). Every template with a grid connection needs it. Review: GK A2.
10. **The grid connection's row in parts:** transformer and breaker each with their own rate and hours, so that a second transformer can be tried (issue 06, condition 11). **The hybrid plant's connection has 110 kV on both sides and no transformer in the template,** so 18.1 of its 18.4 h/yr (30.7 of 34.6 at the proposed bad end) come from a unit it does not have. Breaker alone: 0.3 to 4.0. GK A2 decides; the plant's own step-up transformer, if it is to be counted, gets its own unit.

## What each template lacks (22 December 2026)

Read by building all nine on `claude/sourced-outage-data` @b91c5a4e; the grid connection's value is on `claude/grid-connection-outage-data` @ba7aa942 (OUTAGE-DATA-4). "Lacks" means no value at all; a library value marked assumed counts. "Read" means a published value is in `published-values.md` on that branch, but not in the template yet.

| Template | Units without any failure data | What brings them | After that |
|---|---|---|---|
| Data centre | rooftop solar 4 MW | this issue; value read | as shipped "not reached" already now (37 h/yr against 3); the design found can be decided |
| Data centre, staged | the same | the same | the same |
| Microgrid | wind 6 MW, solar 12 MW | this issue; values read | as shipped "not reached" for the whole site (7.4 h/yr); one or two diesels and one diesel with a second feeder all stay "not decided" (up to 3.06, issue 01, condition 12), see below |
| Microgrid, staged | the same, and new wind and solar of each year | the same | the same |
| Hydrogen hub | public grid, wind, solar, hydrogen store | grid: the data centre's published value, a small addition; wind, solar: read; store: nothing found | needs its yearly-amount goal too (issue 03) |
| Hydrogen hub, staged | the same | the same | the same |
| Ammonia, staged | the same, ammonia synthesis, ammonia tank | synthesis: read, but for a whole gas-fed plant; tank: nothing found | the same |
| Concentrator, staged | public grid, new solar, crusher, three mills, flotation (two), stockpiles, concentrate shed | grid and solar as above; **crusher, mills, flotation, stockpiles: nothing usable found** | stays "not decided" for its yearly amount |
| Hybrid plant | public grid, wind, solar | as above, all read | needs its delivery goal too (issue 03) |

- **The microgrid's sea cable needs none:** it is normally open and supplies nothing. A unit that cannot supply in the run must not count as "without data".
- **Batteries** have the library's 2 % and 24 h, marked as sparse. Gensets, diesels, electrolysers and fuel cells have a value without a source: allowed, marked assumed.
- **Microgrid with one diesel, one feeder, fuel store counted** (`../repro/example_wind_solar_outage.py`, 100,000 draws, goal 3, wind and solar each failing as a whole):

  | Wind out | Solar out | h/yr |
  |---|---|---|
  | never | never | 2.7 (2.6 to 2.8) |
  | 0.31 %, 14 h (best survey) | 0.034 %, 9 h | 2.7 (2.6 to 2.8) |
  | 2.71 %, 158 h (worst survey) | 0.034 %, 9 h | 2.8 (2.7 to 2.8) |
  | 2.71 %, 158 h | 1 %, 72 h (made up, to test) | 2.8 (2.7 to 2.9) |

  The factor of nine between the surveys does not matter here. **But one diesel is still "not decided" (GK A2):** a shared switchgear (0.30 h/yr, library, assumed) is not in the table. Its size is known, so it stands on the upper end as its own line: every connection of the boards counts (issue 01, condition 9). One diesel goes up to 5.3, two diesels up to 5.1: "not decided". One diesel with a second hospital feeder came to 2.95 with these two lines alone; with all of them at their bad ends it is 4.76, not decided (issue 01, condition 12).
- **Order:** the grid connection's PR, then the values already read (solar, wind, public grid, ammonia synthesis), then the machines and stores of point 5.
