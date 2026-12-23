<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Plan for issue 37: a switchboard in two sections as a unit on offer

Status: for GO by GK A2, GK GridSpine and the finance gatekeeper. Owner decision BOARD-SPLIT-1.

The search may split any board of the site in two, with a coupler and second feeders, at a price. One rule for the hours and one for the price, both read from the network. No site and no template is named in the code.

## Built already (this branch)

`services/adequacy/board_faults.py`: from the layout (which breaker is on which section) to hours a year per section, coupler, load breaker and trip. Issue 37's hand-worked table is its test. The two scripts in `repro/` simulate the microgrid.

## Steps

**1. Rates from the shared table.** Every line's normal value and bad end comes from the one table of `claude/assumed-range-templates`. No number is typed in the module or in the tests of the sums. The issue's old table stays as a test of the layout rule, with its rates passed in.

**2. Which layouts are offered.** For each board with at least two infeeds (`can_split`):
- Units and feeders are dealt to the two sections in turn, per kind, largest first. Two feeders to the same place go to different sections. A load with one feeder goes to the section with more supply.
- For each load on the board: one feeder, or a second one from the other section.
- Boards are split independently, so a board behind another board (IT board, hospital) is an offer of its own.
- The layout is shown to the user. Other ways to deal the units are not tried, and the result says so.

**3. The share of a section fault that is short.** For each section of a chosen set, the engine runs once more without the units and feeders of that section and without any battery. The upper end of that run's range is the share. On the microgrid the engine gives 26.0 and 26.2 %, the event simulation 26.0 and 26.7 %, with diesels that always start.
- Leaving out batteries is on the safe side: with the battery left, it was 3 to 5 %.
- For a trip (4 h) the same share is used. GK A2 found 27.4 % for a 4 h event against 27.1 %, so the plan needs a rule for the difference (question 2).

**4. In the search (after PR 2).** The splits do not change the simulated outages of a set, only the added line, so each set is simulated once for all its layouts. The search takes the cheapest set and layout that proves the goal. It adds no look at fresh draws.

**5. Price.** One rule for every board:

| Part | Price | Source |
|---|---|---|
| Coupler | 1 bay at the board's voltage | library; that a coupler costs one bay is **assumed** |
| Division of the board | 1 bay | **assumed**, no source found |
| Second feeder of a load | 2 bays, plus length x cable price | library; the length is an input, 1 km **assumed** |

Bays: EUR 40,300 (11 kV), 69,000 (33 kV), 343,600 (110 kV), 2025 money, lowest short-circuit rating. Cable: the smallest that carries the load's peak. Yearly cost: 1.5 % of the bays and 0.51 % of the cables, 40 years, the project's own rate, all from the library. Not priced, and named: separate rooms or fire walls, automatic transfer, and wiring behind the load's terminals.

**6. In the result.** The layout, its parts and prices, the hours per line, and these sentences where they apply:
- It holds only if a fault in one section cannot damage the other.
- It holds for repair around the clock.
- The count ends at the load's terminals.
- No "reached" at a site whose generators start often, until the engine counts failed starts (E4-40).

The switchgear line and a network state of issue 07 never both count.

## Examples

Data centre, second transformer and 2 generators, every line at its bad end, failed starts not counted:

| Layout | h/yr | Added price, EUR |
|---|---|---|
| One board | 5.48 | 0 |
| Main board in two | 4.93 | 138,000 |
| + second feeders for cooling and offices | 3.33 | + 276,000, + 2 km of 33 kV cable |
| + IT board in two, fed from both | 2.11 | + 120,900 |

The last row is not checked by GK A2. The microgrid does not reach 3 h/yr at the bad ends in any layout (issue 37).

Microgrid, one feeder for the homes, every short hour counted, 650 years, library values for the other lines:

| Line | h/yr |
|---|---|
| Other outages, upper end, and a fault not cleared | 0.916 |
| Section with solar and the homes: 6 connections x 0.139 | 0.834 |
| Section with wind: 5 x 0.139 | 0.695 |
| Coupler | 0.139 |
| Trips, 2 x 0.10 | 0.200 |
| Hospital's board: 3 x 0.139 | 0.417 |
| Breakers of the homes and the hospital, 2 x 0.299 | 0.598 |
| **Sum** | **3.80** |

## Templates

| Template | Boards | Offered |
|---|---|---|
| Data centre | 33 kV main board; 11 kV IT board | main board yes; IT board once it has a second transformer |
| Data centre, staged | same | same, per period |
| Microgrid | 11 kV island board; hospital's board | island yes; hospital once it has a second feeder |
| Microgrid, staged | same | same, per period |
| Hydrogen hub | 110 kV hub | yes, for the electric load; the product goal waits for issue 16 |
| Hydrogen hub, staged | 110 kV hub | same, per period |
| Ammonia, staged | 110 kV hub | same, per period |
| Concentrator, staged | 33 kV site board | not while the grid is its only infeed; yes with a generator or second connection |
| Hybrid plant | - | does not apply: no load of its own; its delivery goal waits for issue 16 |

## Tests, each with a mutant that fails it

- The three of issue 37, and the module's own.
- Two boards split in the same design: each line counted once.
- A second feeder removes the load's breaker line and adds one connection and its price.
- A site where the split never pays: the search keeps one board.
- No name of a template or element changes a result (renamed network, same figures).

## Questions

1. **GK A2:** is dealing the units in turn enough, or must the search try other ways to deal them?
2. **GK A2:** for the 4 h trip, is the long-run share accepted with the small difference named, or do you want a share per duration?
3. **GK GridSpine:** may the price use the lowest short-circuit rating, with a warning when the site's fault level is unknown? Splitting a board with the coupler closed does not lower the fault level.
4. **GK GridSpine:** is the coupler run closed or open? Closed is assumed: a section fault is cleared by opening it, with no interruption of the other section.
5. **Finance:** is one bay for the division acceptable as an assumed price until a quote or a source exists?

## Left out

A third section, a double busbar, a bus tie by cable between two rooms, and repair in normal working hours (430 h).
