<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01 Failure figures in the nine shipped templates, with their sources

Status: ready-for-agent; partly done (#3101), checked 2026-12-30; left: Only the data-centre transformer and hospital feeder have sourced failure figures; the grid connection (which decides the data-centre results), engines, batteries and others still have none.
Type: template data
Owner decision: OUTAGE-DATA-1 (22 December 2026)

The unavailability and repair time of every asset in the nine templates, read from the networks the builders return on master 05ac647b. "Source" is what the code states today.

OUTAGE-DATA-1 has changed two of these figures: the site transformer to 0.002065 and 1,178.5 h, the hospital feeder to 0.000222 and 93.45 h, both from published surveys. `grid_import` and `grid_export` keep their values and are now marked "assumed, no source". The tables below show the state before.

## Set on the asset

| Asset | Unavailability | Repair (h) | Templates | Source |
|---|---|---|---|---|
| `site_transformer` | 0.005 | 72 | data centre, single and staged | none; replaced |
| `hospital_feeder` | 0.01 | 8 | microgrid, single and staged | none; replaced |
| `grid_import` | 0.002 | 12 | data centre, hydrogen hub (each single and staged), ammonia, concentrator, hybrid plant | none |
| `grid_export` | 0.002 | 12 | hybrid plant | none |
| `grid_supply` | 0.0000075 | 0.487 | data centre, single and staged | CEER-ECRB 7th Benchmarking Report (2022), Table 2-18; a service index used as a stand-in, labelled so |
| `genset_*`, `genset_new*` | 0.03 | 24 | data centre, single and staged | none |
| `diesel_*`, `diesel_new*` | 0.05 | 48 | microgrid, single and staged | none |
| `electrolyser`, `electrolyser_new_*` | 0.04 | 48 | hydrogen hub, single and staged; ammonia | none |
| `fuel_cell` | 0.05 | 36 | hydrogen hub, single and staged | none |

The generic site form (`eh_site.py`) is not one of the nine. It uses the same unsourced figures: `grid_import` 0.002 / 12 h, gensets 0.03 / 24 h, and two critical feeders at 0.005 / 72 h each. Its ledger note on common-cause failure quotes 43.8 x beta h/yr, which follows from that 0.005. The site form's feeders (0.005 / 72 h) and that note are unchanged and still have no source; both have to change together.

Offered in the data centre only when the load specification asks for it, so not in the shipped networks: a fuel cell at 0.03 / 24 h. The code calls it "generic, as the gensets", so it has no source of its own.

## Taken from the app's default for the carrier

| Assets | Unavailability | Repair (h) | Templates | Source |
|---|---|---|---|---|
| all batteries, UPS included | 0.02 | 24 | all nine | `occurrence.CARRIER_DEFAULTS`: "utility-scale BESS availability surveys (sparse public data)"; names no document |

## No failure data at all

These assets are treated as never failing, or are left out of the failure ranking:

- wind and PV, existing and new, in every template that has them
- `grid_supply` in the hydrogen, ammonia and concentrator templates; `grid` in the hybrid plant
- `subsea_tie` and `mainland_supply` in the microgrids (the tie is open)
- `haber_bosch`, `h2_storage` and `nh3_tank` in the ammonia template; `h2_storage` in the hydrogen hubs
- `mine`, `crusher`, `mill_1` to `mill_3`, `flotation`, `flotation_2035` and the ore and concentrate stores in the concentrator

## Which of them decide a result

Trial runs on master 05ac647b with the recommended pack, 2,000 draws, goal 3 h/yr. The transformer or feeder is set to almost never fail, so the table shows only the other figures.

| Change | Data centre | Data centre, staged |
|---|---|---|
| all others as shipped | 19.0 h/yr, fail | 11.0 h/yr, fail |
| `grid_import` almost never fails | 0.03, pass | 0.02, pass |
| `grid_import` halved | 9.9, fail | 4.8, inconclusive |
| `grid_import` doubled | 36.9, fail | 21.7, fail |
| gensets halved | 19.0, fail | 10.8, fail |
| gensets doubled | 19.0, fail | 11.5, fail |

| Change | Microgrid | Microgrid, staged |
|---|---|---|
| all others as shipped | 0.0 h/yr, pass | 0.0 h/yr, pass |
| diesels halved | 0.0, pass | 0.0, pass |
| diesels doubled | 2.5, inconclusive | 0.2, pass |
| diesels times four | 14.3, fail | 1.2, pass |

- **`grid_import` decides both data-centre results.** It has no source.
- The gensets hardly move either data centre.
- The diesels matter in the single microgrid only from about twice today's figure.
- The hydrogen, ammonia, concentrator and hybrid templates were not run for this table.
