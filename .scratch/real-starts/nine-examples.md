# The nine examples before and after real starts

Measured on 29 December, the example's own finance inputs (7 % WACC), before tax. Before: master 8f0f1df47. After: this branch with that master. Seven are the same to the cent: plan, comparison site, sizes, NPV, IRR and every yearly cash line.

| | Plan cost, EUR | Site as it stands, EUR | NPV, EUR | IRR | LCOE (real), EUR/MWh |
| --- | --- | --- | --- | --- | --- |
| `eh_datacenter` | 48,127,671 | 46,190,439 | -20,924,962 | -5.4 % | none |
| `eh_datacenter_staged` | 470,630,806 | 461,553,864 | -7,566,699 | -4.5 % | none |
| `eh_h2_hub` | 6,461,640 | 8,780,783 | 9,130,180 | 8.4 % | none |
| `eh_h2_hub_staged` | 119,132,694 | 127,627,775 | 306,790 | 7.0 % | none |
| `eh_microgrid` | 3,470,746 | 3,851,075 | 4,013,874 | 14.2 % | none |
| `eh_microgrid_staged` | 38,395,785 | 90,257,556 | 40,456,899 | 21.6 % | none |
| `eh_ipp_hybrid` | -14,071,778 | none | 55,783,190 | 11.6 % | 54.82 |
| `eh_ammonia_staged` | 124,500,486 → 126,552,248 | 198,491,108 → 201,941,846 | 55,510,449 → 56,285,315 | 20.7 → 19.9 % | none |
| `eh_concentrator_staged` | 185,374,833 → 186,045,748 | 274,516,395 → 274,806,853 | 64,617,640 → 64,350,333 | 23.6 → 23.5 % | 60.83 → 60.80 |

"Same" is exact, for the sizes and every cash line too.

## Ammonia, saved cash per year (million EUR, before → after)

| Years | Before | After | Why |
| --- | --- | --- | --- |
| 2027 to 2029 | 0.01 a year | 0.56 to 0.58 | The site as it stands cannot run its plant at 2.67 t/h for a delivery of 2.08, so it buys some ammonia (0.36) and more electricity (0.2) |
| 2030 to 2034 | 8.32 to 8.99 | 8.16 to 8.82 | The plan buys more grid electricity (0.48 for 0.18 a year) to keep the plant at or above its minimum; so does the site |
| 2035 to 2044 | 14.01 to 16.72 | 14.63 to 17.45 | A larger second electrolyser: the plan buys less ammonia (8.43 for 9.36 in 2035) |

First payment 2.07 → 4.34 million: the hydrogen store grows from 34 to 72 MWh. Payback 11.0 → 11.4 years. Sizes: electrolyser 2030 18.7 → 17.9 MW, 2035 10.7 → 12.8 MW; solar 2035 13.2 → 15.4 MW; ammonia tank 205 → 151 MWh.
Possible error of the NPV from the two gaps: about 27,000 EUR.

## Concentrator

The plan stopped at its limit of one hour (before: 49 s); the site as it stands took 204 s (before: 8 s). An earlier run to 0.1 % reached 186,043,873 EUR in 545 s: here the finer gap costs an hour and gives no better plan. Its gap after the hour: 0.102 % (about 190,000 EUR); the repeat gave the same plan. The earlier run is within 0.083 % of the same bound. Payback 8.71 → 8.73 years. Saved cash 5.43 → 5.37 million EUR in 2027, 8.78 → 8.77 in 2030, 12.63 in 2035 both times. New in the plan: 28.6 t of ore stockpile in 2030; solar and battery the same to 0.2 MW.
