<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Cost per purchase year (input for P5)

Today the 2027, 2030 and 2035 candidates of the staged templates carry the same cost. The defaults pack already takes its values from technology-data v0.14.0, which ships one file per year, so a path needs no new source.

Investment cost, from `outputs/costs_<year>.csv` of [technology-data v0.14.0](https://github.com/PyPSA/technology-data/tree/v0.14.0/outputs), row `investment`, read on 22 December 2026:

| Technology (row name) | Unit | 2025 | 2030 | 2035 | 2040 |
|---|---|---|---|---|---|
| `solar-utility` | EUR/kW | 594.86 | 482.48 | 442.93 | 403.38 |
| `onwind` | EUR/kW | 1,438.88 | 1,383.31 | 1,344.57 | 1,305.83 |
| `battery storage` | EUR/kWh | 250.03 | 189.86 | 157.77 | 125.68 |
| `battery inverter` | EUR/kW | 287.47 | 213.93 | 173.82 | 133.71 |
| `electrolysis` | EUR/kW | 2,263.20 | 1,886.00 | 1,697.40 | 1,508.80 |
| `fuel cell` | EUR/kW | 1,602.96 | 1,469.38 | 1,369.20 | 1,269.01 |
| `OCGT` | EUR/kW | 593.90 | 581.39 | 573.58 | 565.77 |
| `CCGT` | EUR/kW | 1,142.11 | 1,108.72 | 1,098.70 | 1,088.68 |
| `Haber-Bosch` | EUR/kW NH3 | 2,048.15 | 1,842.99 | 1,675.19 | 1,507.38 |
| `hydrogen storage tank type 1 including compressor` | EUR/kWh | 68.13 | 60.05 | 48.11 | 36.17 |

Mostly from the Danish Energy Agency's catalogues; electrolysis cites private communications and the IEA.

**Open for P5 and the finance gatekeeper:**

- Which row each candidate uses, checked against the pack's own value for its year. Diesel gensets: not looked up beyond `oil`.
- 2027 lies between two files: linear between 2025 and 2030 is an assumption and must be marked.
- The money year of these files against the pack's (MONEY-YEAR-1). I did not check it.
- No path for transformers, cables, switchgear and UPS here: constant until a source is found, marked.
- The user can change every value. A user's own cost is never overwritten by the path.
