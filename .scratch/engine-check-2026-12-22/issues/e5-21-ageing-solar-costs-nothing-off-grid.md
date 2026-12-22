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
