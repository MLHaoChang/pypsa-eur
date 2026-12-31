<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E5-21 · A · Without a grid, ageing solar and wind cost the project nothing

Status: needs-triage

**Wrong.** When solar or wind plant ages, the case adds the energy bought from the grid to replace it (`bill_degradation` lines, `services/results/finance_case.py`). On an off-grid site a diesel or gas unit replaces it, and that fuel is never added. The NPV and IRR are those of plant that does not age.

| Solar ageing per year | NPV, `eh_microgrid_staged` | NPV, `eh_microgrid` |
|---|---|---|
| 0 % | 25 200 746 | 1 653 691 |
| 0.5 % (as shipped) | 25 200 746 | 1 653 691 |
| 5 % | 25 200 746 | 1 653 691 |

The LCOE does move, because it divides by the aged output. The sensitivity "Degradation" low step therefore equals the base case on such a site.

**Size.** For the 30 MW of new solar in `eh_microgrid_staged` at 0.5 % a year, the missing diesel is worth about 0.39 m EUR of NPV after tax (0.52 m before), 1.6 % of the NPV shown. It grows with the ageing rate and the fuel price. On a site with a grid (`eh_concentrator_staged`) the same ageing is charged: up to 1.23 m EUR in the last year.

**Routes.** (1) The engine with four ageing rates (`e5-scripts/age.py`). (2) A small separate optimisation of the island with the built sizes fixed (`e5-scripts/agesolve.py`). With solar at 100, 98, 95 and 90 % it burns 1 721, 1 827, 1 986 and 2 263 MWh of diesel in 2030; the app burns 1 721 at 100 %.

The case carries a note that the effect "covers only the bill items priced by volume". It does not say that fuel burned on site is left out.

**Fix, for the builder.** Add the fuel of the on-site unit that replaces the lost energy, from its output when the plant is new and when it is aged. Until then say plainly beside the NPV: "The extra fuel burned as solar and wind age is not included."

**Test.** On an off-grid case a higher ageing rate lowers the NPV.

## Measured again (2026-12-29, master) and plan

Reproduced: `eh_microgrid` has an NPV of 2 443 856 and `eh_microgrid_staged` of 27 422 713 at 0, 0.5 and 5 % ageing. `eh_datacenter` and `eh_datacenter_staged` do not move either.

**The size given above is not right.** Eight of the nine templates compare the project with the site as it stands today, and the solar already on the site ages in both. The loss on today's site has to be taken off. Then ageing costs the project more on `eh_microgrid`, and *less than nothing* on `eh_microgrid_staged`: today's site has fewer panels, wastes less and burns more diesel for each MWh it loses.

EUR a year for each 1 % of output lost by all solar and wind that ages, before escalation and tax:

| Template | Year | Charged today | Project side | Site today | Right: project less today |
|---|---|---|---|---|---|
| `eh_ammonia_staged` | 2027 | 135 | 1 705 | 1 714 | -9 |
| | 2030 | 4 927 | 38 628 | 16 999 | 21 629 |
| | 2035 | 3 097 | 62 514 | 16 999 | 45 515 |
| `eh_concentrator_staged` | 2027 | 59 053 | 47 549 | 0 | 47 549 |
| | 2030 | 92 411 | 36 973 | 0 | 36 973 |
| | 2035 | 122 783 | 47 954 | 0 | 47 954 |
| `eh_datacenter` | 2030 | 0 | 14 429 | 14 429 | 0 |
| `eh_datacenter_staged` | 2027 | 0 | 12 270 | 12 270 | 0 |
| | 2030, 2035 | 0 | 10 680 | 10 680 | 0 |
| `eh_h2_hub` | 2030 | 4 722 | 61 050 | 79 016 | -17 966 |
| `eh_h2_hub_staged` | 2027 | 0 | 18 662 | 18 662 | 0 |
| | 2030 | 2 927 | 44 738 | 40 883 | 3 855 |
| | 2035 | 5 143 | 51 011 | 40 883 | 10 128 |
| `eh_ipp_hybrid` | 2030 | 136 951 | 140 713 | 0 | 140 713 |
| `eh_microgrid` | 2030 | 0 | 64 524 | 23 049 | 41 474 |
| `eh_microgrid_staged` | 2027 | 0 | 14 160 | 23 032 | -8 872 |
| | 2030 | 0 | 19 821 | 41 582 | -21 761 |
| | 2035 | 0 | 20 619 | 53 023 | -32 404 |

How: both sides solved again by the app's own solver, sizes fixed, the solar and wind that age at 98, 95 and 90 % of their output (`e5-scripts/ageing_reference.py`, `ageing_table.py`; the table is the 95 % point). It counts fuel, energy prices and unmet product. It does not count monthly demand charges, and it takes every unit as equally old, which is too much for units of a later stage.

Corrected 2026-12-30: the `eh_microgrid_staged` project side was first solved without the project's folder, so its reserve rule was dropped. The rows above are with it. All other project and today's-site figures came out the same again.

**What is wrong in the method.** `_c5_pair` charges a share of (bill of the comparison site less bill of the project), the share being the unit's part of the generation on site.
1. Off grid there is no bill, so it is 0.
2. That difference is what the whole investment saves, batteries included, not what the panels give. `eh_concentrator_staged` is charged up to 2.6 times too much.
3. Solar that stands today gets a share of what the new plant saves, and its loss on today's site is not counted.

**Ways to do it**
- **A. Solve each side once more with aged output (recommended).** Sizes fixed, each unit at the output it has left at the end of the case; the difference of the ledger's lines, side by side, replaces the pair and moves in a straight line with the ageing. Any fuel, battery and export is covered, with no rule about which unit steps in. Price: up to two more solves (2 to 19 s each on the templates), counted and cached like the baseline's. A run whose budget has no room for them says that the effect is not established.
- **B. Price the lost MWh with the hourly prices of the two solves we have.** No more solves, but wrong where the prices sit on an edge: `eh_h2_hub` project side 29 443 against 61 050, `eh_ammonia_staged` 2030 13 845 against 38 628.
- **C. Keep the pair, add the fuel of the cheapest unit with room, hour by hour.** Not measured. It leaves faults 2 and 3 in place.

**How straight is the line?** Per 1 %, the 90 % point lies 1 to 8 % above the 95 % point for most project sides. It is 16 % above on `eh_ammonia_staged` 2030 (38 628 and 44 827), 14 % on `eh_microgrid_staged` 2035. The first 2 % cost less still: on that same case 12 295 per 1 %.

**Asked of the finance reviewer**
1. A, B or C?
2. Is it right that solar standing today ages on both sides, so that ageing can raise the NPV of a project?
3. With A: is one point at the end of the case enough, or one at half the ageing as well (two more solves)?
4. With A, the export and market revenue of `eh_ipp_hybrid` now ages by share of generation. Take it from the same solve, or leave it (136 951 against 140 713)?

**Until it is built**, a line beside the NPV, on every case with ageing solar or wind: "The value lost as solar and wind age is a rough estimate. Extra fuel burned on site is not included." It can go out first as its own small PR.

**Tests.** Not "a higher rate lowers the NPV", which is false for `eh_microgrid_staged`. Instead: (a) an off-grid site with new solar only loses value as the rate rises; (b) the same site with the solar standing on both sides and no other change moves by 0; (c) the yearly charge equals a separate solve at the aged output, on a site with a grid, one without, one with a full connection and one with exports; (d) at 0 % the case is unchanged to the cent. Before and after for all nine templates.
