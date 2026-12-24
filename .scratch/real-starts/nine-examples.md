# The nine examples before and after real starts

Before: master 4f40cbb7 with #3213 at 2c4bef92 (the ammonia example's existing tank is on both sides). After: 6d94af86. The example's own finance inputs with an 8 % WACC; before tax. The later commits change no number here.

| Example | Plan cost before → after, EUR | Site as it stands before → after, EUR | NPV before → after, EUR | IRR before → after |
| --- | --- | --- | --- | --- |
| eh_datacenter | 49,051,406, same | 47,174,332, same | -20,907,562, same | -6.1 %, same |
| eh_datacenter_staged | 470,502,500, same | 461,707,430, same | -7,172,797, same | -5.2 %, same |
| eh_h2_hub | 6,461,640, same | 8,780,783, same | 1,223,428, same | 8.2 %, same |
| eh_h2_hub_staged | 119,132,694, same | 127,627,775, same | -6,564,474, same | 7.0 %, same |
| eh_microgrid | 3,470,746, same | 3,851,075, same | 3,133,537, same | 13.9 %, same |
| eh_microgrid_staged | 38,304,608, same | 90,257,556, same | 34,475,169, same | 21.4 %, same |
| eh_ipp_hybrid | -14,071,779, same | none | 37,105,569, same | 11.2 %, same |
| eh_ammonia_staged | 124,500,486 → 126,552,248 | 198,491,108 → 201,941,846 | 46,734,410 → 47,132,332 | 20.6 → 19.9 % |
| eh_concentrator_staged | 185,374,833 → 186,079,294 | 274,516,395 → 274,806,853 | 55,992,371 → 55,705,031 | 23.4 → 23.3 % |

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
