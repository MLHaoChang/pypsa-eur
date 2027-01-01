# Land for large groups of units

Measured on master `bab0341b5ee4b11cf852d72d3122dcadedf04776`.
Each cell gives the drawn land → full-grid land in m² and the percentage
change relative to the drawn land. A dash means the drawn land is zero.
Columns are unit counts for entries with a fixed unit rating, including
compressed-air receivers. For entries without a fixed unit rating, the
columns are values of the size input in the entry's units (MW, MWh or MVA).
Yards and other fixed-size infrastructure take the default geometry inputs.

Regenerate the table from `pypsa-gui/frontend`:

```sh
LAND_OF_UNITS_TABLE=1 npx vitest run --silent=false --disableConsoleIntercept src/site3d/landOfUnits.test.ts
```

| Library entry | 1 | 60 | 120 | 121 | 240 | 241 | 600 | 1200 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| pvRoof | 0.00 → 0.00 (—) | 0.00 → 0.00 (—) | 0.00 → 0.00 (—) | 0.00 → 0.00 (—) | 0.00 → 0.00 (—) | 0.00 → 0.00 (—) | 0.00 → 0.00 (—) | 0.00 → 0.00 (—) |
| pv | 25000.00 → 25000.00 (0.00%) | 1500000.00 → 1500000.00 (0.00%) | 3000000.00 → 3000000.00 (0.00%) | 3025000.00 → 3025000.00 (0.00%) | 6000000.00 → 6000000.00 (0.00%) | 6025000.00 → 6025000.00 (0.00%) | 15000000.00 → 15000000.00 (0.00%) | 30000000.00 → 30000000.00 (0.00%) |
| wind | 19600.00 → 19600.00 (0.00%) | 14523600.00 → 14523600.00 (0.00%) | 29811600.00 → 29811600.00 (0.00%) | 31085600.00 → 30830800.00 (-0.82%) | 59623200.00 → 60387600.00 (1.28%) | 61916400.00 → 61406800.00 (-0.82%) | 149058000.00 → 152115600.00 (2.05%) | 298116000.00 → 304995600.00 (2.31%) |
| gasTurbine | 1379.04 → 1379.04 (0.00%) | 1589.93 → 1589.93 (0.00%) | 2786.85 → 2786.85 (0.00%) | 2806.15 → 2806.15 (0.00%) | 5027.85 → 5027.85 (0.00%) | 5046.07 → 5046.07 (0.00%) | 11376.00 → 11376.00 (0.00%) | 21561.11 → 21561.11 (0.00%) |
| gridConnection | 864.00 → 864.00 (0.00%) | 864.00 → 864.00 (0.00%) | 864.00 → 864.00 (0.00%) | 864.00 → 864.00 (0.00%) | 864.00 → 864.00 (0.00%) | 864.00 → 864.00 (0.00%) | 864.00 → 864.00 (0.00%) | 864.00 → 864.00 (0.00%) |
| thermal | 39.53 → 39.53 (0.00%) | 4739.08 → 4739.08 (0.00%) | 9754.76 → 9754.76 (0.00%) | 5240.65 → 10256.33 (95.71%) | 9754.76 → 19786.12 (102.84%) | 6745.35 → 20287.69 (200.77%) | 9754.76 → 49880.20 (411.34%) | 9754.76 → 100037.00 (925.52%) |
| flywheel | 6.25 → 6.25 (0.00%) | 866.25 → 866.25 (0.00%) | 1790.25 → 1790.25 (0.00%) | 1020.25 → 1944.25 (90.57%) | 1790.25 → 3638.25 (103.23%) | 1328.25 → 3792.25 (185.51%) | 1790.25 → 9182.25 (412.90%) | 1790.25 → 18422.25 (929.03%) |
| pumpedHydro | 3216.00 → 3216.00 (0.00%) | 5670.26 → 5670.26 (0.00%) | 10699.84 → 10699.84 (0.00%) | 10783.10 → 10783.10 (0.00%) | 20624.51 → 20624.51 (0.00%) | 20706.82 → 20706.82 (0.00%) | 50068.71 → 50068.71 (0.00%) | 98794.71 → 98794.71 (0.00%) |
| caes | 753.61 → 753.61 (0.00%) | 42252.35 → 42252.35 (0.00%) | 91876.66 → 91876.66 (0.00%) | 77899.48 → 94596.31 (21.43%) | 165080.41 → 209171.22 (26.71%) | 153892.21 → 212802.31 (38.28%) | 371278.39 → 650133.19 (75.11%) | 700802.86 → 1588113.40 (126.61%) |
| h2store | 60.00 → 60.00 (0.00%) | 6240.00 → 6240.00 (0.00%) | 12740.00 → 12740.00 (0.00%) | 6890.00 → 13390.00 (94.34%) | 12740.00 → 25740.00 (102.04%) | 8840.00 → 26390.00 (198.53%) | 12740.00 → 64740.00 (408.16%) | 12740.00 → 129740.00 (918.37%) |
| thermalStore | 144.00 → 144.00 (0.00%) | 14160.00 → 14160.00 (0.00%) | 28560.00 → 28560.00 (0.00%) | 15120.00 → 29520.00 (95.24%) | 28560.00 → 57360.00 (100.84%) | 19920.00 → 58320.00 (192.77%) | 28560.00 → 143760.00 (403.36%) | 28560.00 → 287760.00 (907.56%) |
| dcUps | 14.88 → 14.88 (0.00%) | 1671.39 → 1671.39 (0.00%) | 3408.93 → 3408.93 (0.00%) | 1845.14 → 3582.68 (94.17%) | 3408.93 → 6884.01 (101.94%) | 2366.41 → 7057.76 (198.25%) | 3408.93 → 17309.25 (407.76%) | 3408.93 → 34684.65 (917.46%) |
| bess | 29.52 → 29.52 (0.00%) | 1960.31 → 1960.31 (0.00%) | 3761.28 → 3761.28 (0.00%) | 1960.31 → 4018.56 (105.00%) | 3761.28 → 7620.51 (102.60%) | 2732.15 → 7877.79 (188.34%) | 3761.28 → 19198.20 (410.42%) | 3761.28 → 38494.35 (923.44%) |
| store | 16.00 → 16.00 (0.00%) | 61.30 → 61.30 (0.00%) | 97.32 → 97.32 (0.00%) | 97.86 → 97.86 (0.00%) | 154.48 → 154.48 (0.00%) | 154.91 → 154.91 (0.00%) | 284.55 → 284.55 (0.00%) | 451.70 → 451.70 (0.00%) |
| electrolyser | 276.60 → 276.60 (0.00%) | 5467.88 → 5467.88 (0.00%) | 10184.36 → 10184.36 (0.00%) | 5782.31 → 10498.79 (81.57%) | 10184.36 → 19617.32 (92.62%) | 7354.47 → 19931.75 (171.02%) | 10184.36 → 47916.20 (370.49%) | 10184.36 → 95081.00 (833.60%) |
| fuelCell | 14.88 → 14.88 (0.00%) | 1975.84 → 1975.84 (0.00%) | 4044.88 → 4044.88 (0.00%) | 2182.74 → 4251.78 (94.79%) | 4044.88 → 8182.96 (102.30%) | 2803.46 → 8389.86 (199.27%) | 4044.88 → 20597.20 (409.22%) | 4044.88 → 41287.60 (920.74%) |
| heatPump | 51.48 → 51.48 (0.00%) | 2255.44 → 2255.44 (0.00%) | 4324.48 → 4324.48 (0.00%) | 2462.34 → 4531.38 (84.03%) | 4324.48 → 8462.56 (95.69%) | 3083.06 → 8669.46 (181.20%) | 4324.48 → 20876.80 (382.76%) | 4324.48 → 41567.20 (861.21%) |
| chp | 527.96 → 527.96 (0.00%) | 1623.92 → 1623.92 (0.00%) | 2986.26 → 2986.26 (0.00%) | 3008.56 → 3008.56 (0.00%) | 5615.84 → 5615.84 (0.00%) | 5637.47 → 5637.47 (0.00%) | 13271.35 → 13271.35 (0.00%) | 25784.71 → 25784.71 (0.00%) |
| offtake | 24.00 → 24.00 (0.00%) | 2640.00 → 2640.00 (0.00%) | 5340.00 → 5340.00 (0.00%) | 2820.00 → 5520.00 (95.74%) | 5340.00 → 10740.00 (101.12%) | 3720.00 → 10920.00 (193.55%) | 5340.00 → 26940.00 (404.49%) | 5340.00 → 53940.00 (910.11%) |
| dcCooling | 72.00 → 72.00 (0.00%) | 3002.00 → 3002.00 (0.00%) | 5852.00 → 5852.00 (0.00%) | 3192.00 → 6042.00 (89.29%) | 5852.00 → 11552.00 (97.40%) | 4142.00 → 11742.00 (183.49%) | 5852.00 → 28652.00 (389.61%) | 5852.00 → 57152.00 (876.62%) |
| dataHall | 800.00 → 800.00 (0.00%) | 48000.00 → 48000.00 (0.00%) | 96000.00 → 96000.00 (0.00%) | 96800.00 → 96800.00 (0.00%) | 192000.00 → 192000.00 (0.00%) | 192800.00 → 192800.00 (0.00%) | 480000.00 → 480000.00 (0.00%) | 960000.00 → 960000.00 (0.00%) |
| load | 800.00 → 800.00 (0.00%) | 48000.00 → 48000.00 (0.00%) | 96000.00 → 96000.00 (0.00%) | 96800.00 → 96800.00 (0.00%) | 192000.00 → 192000.00 (0.00%) | 192800.00 → 192800.00 (0.00%) | 480000.00 → 480000.00 (0.00%) | 960000.00 → 960000.00 (0.00%) |
| transformer | 34.02 → 34.02 (0.00%) | 123.29 → 123.29 (0.00%) | 167.34 → 167.34 (0.00%) | 167.98 → 167.98 (0.00%) | 232.33 → 232.33 (0.00%) | 232.80 → 232.80 (0.00%) | 369.89 → 369.89 (0.00%) | 536.89 → 536.89 (0.00%) |
| dcSubstation | 34.02 → 34.02 (0.00%) | 123.29 → 123.29 (0.00%) | 167.34 → 167.34 (0.00%) | 167.98 → 167.98 (0.00%) | 232.33 → 232.33 (0.00%) | 232.80 → 232.80 (0.00%) | 369.89 → 369.89 (0.00%) | 536.89 → 536.89 (0.00%) |
| feeder | 24.00 → 24.00 (0.00%) | 24.00 → 24.00 (0.00%) | 24.00 → 24.00 (0.00%) | 24.00 → 24.00 (0.00%) | 24.00 → 24.00 (0.00%) | 24.00 → 24.00 (0.00%) | 24.00 → 24.00 (0.00%) | 24.00 → 24.00 (0.00%) |
| manifold | 200.00 → 200.00 (0.00%) | 200.00 → 200.00 (0.00%) | 200.00 → 200.00 (0.00%) | 200.00 → 200.00 (0.00%) | 200.00 → 200.00 (0.00%) | 200.00 → 200.00 (0.00%) | 200.00 → 200.00 (0.00%) | 200.00 → 200.00 (0.00%) |
| dcSwitchgear | 144.00 → 144.00 (0.00%) | 144.00 → 144.00 (0.00%) | 144.00 → 144.00 (0.00%) | 144.00 → 144.00 (0.00%) | 154.48 → 154.48 (0.00%) | 154.91 → 154.91 (0.00%) | 284.55 → 284.55 (0.00%) | 451.70 → 451.70 (0.00%) |
| switchyard | 600.00 → 600.00 (0.00%) | 600.00 → 600.00 (0.00%) | 600.00 → 600.00 (0.00%) | 600.00 → 600.00 (0.00%) | 600.00 → 600.00 (0.00%) | 600.00 → 600.00 (0.00%) | 600.00 → 600.00 (0.00%) | 600.00 → 600.00 (0.00%) |


The hand check for 121 battery containers at 4 MWh each gives 8 columns
and 16 rows. Width is `8 × (6.1 + 1.5) − 1.5 + 6 = 65.3 m`, including
the PCS strip. Depth is `16 × (2.44 + 1.5) − 1.5 = 61.54 m`. Their
product is `4,018.562 m²`. The drawing uses 61 representatives in 8 rows
and reports `1,960.306 m²`, down from `3,761.280 m²` at 120 units.

The pinned hydrogen tank entry widens to keep at most six rows. At 121 tanks
its full grid has 21 columns and six rows, or `103 × 130 = 13,390 m²`.
The drawing reports `6,890 m²` at 121, down from `12,740 m²` at 120.

Wind already multiplies the drawn area by the number of turbines per
representative. That approximation can land above or below the full grid.
At 121 turbines the drawn estimate is 31.0856 km² and the full grid takes
30.8308 km² (−0.82%). At 240 and 1,200 turbines the full grid reads 1.28%
and 2.31% larger, respectively. Both methods include the same rotor margin
per rectangular group. Ground PV takes its area from capacity and rooftop
PV uses zero land, so their drawing limits do not change reported land.

## Shipped project templates

Input inventory uses the nominal sizes from the shipped template definitions
in `pypsa-gui/backend/project_templates/` and the matching and installed
sizing rules in `assetLibrary.ts` and `sizing.ts`. Counts are per component,
with all template buses eligible for matching. They describe the geometry
assigned by the library. No dispatch, expansion or other solve was run. In
particular, unbuilt candidates are measured at their installed sizes.
Fixed templates use the default builder inputs. The generic site has five
form presets, measured individually. Areas are per listed component.

| Template | Entry | Components above 120 units (count) | Drawn land m² | Full-grid land m² |
| --- | --- | --- | ---: | ---: |
| `3bus` | — | None | — | — |
| `ieee14` | `thermal` | `Coal 1` (133) | 5,742.22 | 11,259.46 |
| `belgium` | — | Unverified. File-only template, artifact absent. | — | — |
| `ieee39` | `thermal` | `G_BUS_30` (416) | 8,751.62 | 34,833.16 |
| `ieee39` | `thermal` | `G_BUS_32` (290) | 8,250.06 | 24,300.23 |
| `ieee39` | `thermal` | `G_BUS_33` (261) | 7,246.92 | 21,792.39 |
| `ieee39` | `thermal` | `G_BUS_34` (204) | 8,250.06 | 16,776.71 |
| `ieee39` | `thermal` | `G_BUS_35` (275) | 7,748.49 | 22,795.53 |
| `ieee39` | `thermal` | `G_BUS_36` (232) | 9,754.76 | 19,284.55 |
| `ieee39` | `thermal` | `G_BUS_37` (226) | 9,253.19 | 18,782.98 |
| `ieee39` | `thermal` | `G_BUS_38` (346) | 9,754.76 | 28,814.34 |
| `ieee39` | `thermal` | `G_BUS_39` (440) | 9,253.19 | 36,839.43 |
| `ieee39` | `thermal` | `SLK_BUS_31` (1,200) | 9,754.76 | 100,037.00 |
| `ieee39` | `pv` | `S_BUS_34` (69,410), `S_BUS_36` (69,410) | 12,500,000.00 | 12,500,000.00 |
| `eh_datacenter` | `pvRoof` | `rooftop_pv` (1,200) | 0.00 | 0.00 |
| `eh_datacenter_staged` | `pvRoof` | `rooftop_pv` (1,200) | 0.00 | 0.00 |
| `eh_h2_hub` | `pv` | `solar_park` (11,132) | 2,000,000.00 | 2,000,000.00 |
| `eh_microgrid` | `pv` | `pv_plant` (1,666) | 300,000.00 | 300,000.00 |
| `eh_h2_hub_staged` | `pv` | `solar_park` (11,132) | 2,000,000.00 | 2,000,000.00 |
| `eh_microgrid_staged` | `pv` | `pv_plant` (1,666) | 300,000.00 | 300,000.00 |
| `eh_ammonia_staged` | `pv` | `solar_park` (19,430) | 3,500,000.00 | 3,500,000.00 |
| `eh_concentrator_staged` | `thermal` | `mine` (480) | 9,754.76 | 39,848.84 |
| `eh_concentrator_staged` | `thermal` | `__lost_concentrate` (195) | 8,250.06 | 16,275.14 |
| `eh_ipp_hybrid` | `pv` | `pv_plant` (5,792) | 1,041,666.67 | 1,041,666.67 |
| `eh_site (industrial)` | `pv` | `site_pv` (140) | 25,000.00 | 25,000.00 |
| `eh_site (commercial)` | — | None | — | — |
| `eh_site (hospital)` | — | None | — | — |
| `eh_site (campus)` | `pv` | `site_pv` (280) | 50,000.00 | 50,000.00 |
| `eh_site (other)` | `pv` | `site_pv` (140) | 25,000.00 | 25,000.00 |

The registered, file-only `belgium` template is excluded from the measured
inventory. Neither `pypsa-gui/backend/project_templates/belgium/network.nc`
nor its source `resources/test-elec/networks/base_s_5_elec_.nc` is present in
the pinned checkout. No count is inferred. The default library classifies
the IEEE 39 import slack and the concentrator's `mine` and
`__lost_concentrate` rows under the `thermal` fallback. Their rows are
included to show the current sizing rules, which model the last two from
process capacities and the shortfall row as virtual supply.

## Later connection

At this base, `pypsa-gui/frontend/src/site3d/fit.ts:58–59` sums object land.
When site fit is wired to the new calculation, give those sums a scalar land
value computed with `landOf` where `site3d/layout.ts:143–163` already has the
geometry and size input. Keep user-specified footprints, rooftop placement
and the drawing footprint for packing. Road allowance and spare land between
groups belong to the separate site calculation.

The page text can read “The 3D view shows representative units for large
groups. Reported land uses the full number of units.”
