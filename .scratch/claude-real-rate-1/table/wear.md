# Issue 05: the nine examples before and after

Before: REAL-RATE PR A. After: the sizing also charges the wear of the cells. One full solve and one investment case each. Sizes in MW, NPV after tax in million EUR.

| Example | Battery before | Battery after | Investment before | Investment after | Cycles a year after | NPV before | NPV after |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Hybrid plant | 46.8 | none | 130.9 | 103.1 | | 8.81 | 28.75 |
| Hydrogen hub | 2.1 | none | 79.6 | 77.9 | | -3.41 | -2.08 |
| Concentrator | 1.0 + 18.0 | 5.2 (2030) | 74.9 | 53.9 | 310 to 322 | 38.80 | 43.26 |
| Staged microgrid | 6.4 + 6.4 + 2.6 | 6.0 + 4.9 + 2.1 | 29.5 | 33.6 | 134 to 231 | 25.41 | 27.18 |
| Microgrid | 7.5 | 7.5 | 7.3 | 7.3 | 150 | 1.65 | 2.33 |
| Staged data centre | 0.7 + 0.4 | none | 12.7 | 12.3 | | -6.55 | -6.41 |
| Data centre | none | none | 21.3 | 21.3 | | -17.78 | -17.78 |
| Staged hydrogen hub | none | none | 131.5 | 131.5 | | -9.96 | -9.96 |
| Ammonia | none | none | 63.8 | 63.8 | | 40.12 | 40.12 |

Investment: upfront cost of everything the solve sized, all stages added, million EUR, not discounted, without later replacements.

## Hybrid plant with a better wear curve

The curve's cycle life changed in the sizing and the finance step alike (`CYCLE_LIFE` in `measure_template.py`).

| Cycles to end of life | Battery | Cycles a year | Cell life in the sizing | Investment | NPV after tax | NPV before tax |
| --- | --- | --- | --- | --- | --- | --- |
| 6,000 (used now) | none | | | 103.1 | 28.75 | 53.10 |
| 12,000 | 17.5 | 419 | 13.5 years | 113.5 | 26.57 | 51.80 |
| 18,000 | 40.1 | 456 | 16.5 years | 126.9 | 26.02 | 53.02 |

So the battery comes back, but it still lowers the NPV, by 2.2 to 2.7 million EUR after tax. Wear is then no longer the cause. Not yet explained; the two known differences left are the end value (issue 02) and the tax (issue 06).

## Notes

- The hybrid plant and the hydrogen hub agree with the earlier runs that forced the finance step's life by hand (28.75 and -2.07).
- The hybrid plant's flat 2 EUR/MWh on its battery is gone: the wear replaces it.
- The curve is a generic placeholder, marked assumed. A supplier's better curve would bring batteries back.
- Staged hydrogen hub and ammonia: the plan costs the same to the euro; the NPV moves by less than 1,000 EUR between plans of equal cost.

All sizes, the charge per battery and period, and both lives:

```text
== eh_microgrid completed obj 3363291 -> 3470746
   storage_units:bess_new               7.519 ->     7.519
   NPV post tax 1653691.1206072653 -> 2333495.633226334 | pre 3034836.303568083 -> 3880952.274380544 {'status': 'done', 'error': None}
   W bess_new None E 30.08 cyc 150  107455 EUR/yr life 16.69 of 25.0
   finance life [('bess_new', 18.0)]
== eh_datacenter completed obj 49051406 -> 49051406
   storage_units:bess_new              -0.000 ->    -0.000
   storage_units:bess_smoothing_new    -0.000 ->    -0.000
   NPV post tax -17784674.58255363 -> -17784674.582486697 | pre -20547070.624857757 -> -20547070.62476872 {'status': 'done', 'error': None}
   W bess_new None E -0.00 cyc 0  0 EUR/yr life None of 25.0
   W bess_smoothing_new None E -0.00 cyc 0  0 EUR/yr life None of 25.0
   finance life []
== eh_h2_hub completed obj 7773621 -> 7775921
   generators:wind_new                 34.489 ->    36.799
   generators:solar_new                44.794 ->    40.722
   storage_units:bess_new               2.140 ->    -0.000
   NPV post tax -3409119.106455628 -> -2076498.0072007515 | pre 6485704.352028925 -> 7990327.093822394 {'status': 'done', 'error': None}
   W bess_new None E -0.00 cyc 0  0 EUR/yr life None of 25.0
   finance life []
== eh_ipp_hybrid completed obj -6604241 -> -6069372
   storage_units:bess                  46.797 ->    -0.000
   NPV post tax 8810160.64822218 -> 28750926.886107452 | pre 32228827.387465004 -> 53104869.41606037 {'status': 'done', 'error': None}
   W bess None E -0.00 cyc 0  0 EUR/yr life None of 25.0
   finance life []
== eh_microgrid_staged completed obj 33953133 -> 38304608
   generators:wind_new_2027            -0.000 ->     3.719
   generators:pv_new_2035              10.000 ->     8.923
   generators:wind_new_2035            -0.000 ->     1.281
   storage_units:bess_new_2027          6.390 ->     6.000
   storage_units:bess_new_2030          6.390 ->     4.923
   storage_units:bess_new_2035          2.648 ->     2.133
   NPV post tax 25405494.988267113 -> 27181893.326015394 | pre 37563759.56121227 -> 40168838.675169826 {'status': 'done', 'error': None}
   W bess_new_2027 2027 E 24.00 cyc 134  69017 EUR/yr life 17.8 of 25.0
   W bess_new_2027 2030 E 24.00 cyc 134  68932 EUR/yr life 17.81 of 25.0
   W bess_new_2027 2035 E 24.00 cyc 154  90288 EUR/yr life 16.41 of 25.0
   W bess_new_2030 2030 E 19.69 cyc 210  121806 EUR/yr life 13.53 of 25.0
   W bess_new_2030 2035 E 19.69 cyc 231  139685 EUR/yr life 12.69 of 25.0
   W bess_new_2035 2035 E 8.53 cyc 203  50053 EUR/yr life 13.85 of 25.0
   finance life []
== eh_datacenter_staged completed obj 470375611 -> 470502500
   generators:genset_new_2030           0.041 ->     0.754
   generators:genset_new_2035          16.687 ->    17.044
   storage_units:bess_smoothing_new    -0.000 ->    -0.000
   storage_units:bess_new_2027         -0.000 ->    -0.000
   storage_units:bess_new_2030          0.713 ->    -0.000
   storage_units:bess_new_2035          0.357 ->    -0.000
   NPV post tax -6553092.56706682 -> -6408329.386419363 | pre -7502026.661620132 -> -7338739.928838831 {'status': 'done', 'error': None}
   W bess_smoothing_new 2027 E -0.00 cyc 0  0 EUR/yr life None of 25.0
   W bess_smoothing_new 2030 E -0.00 cyc 0  0 EUR/yr life None of 25.0
   W bess_smoothing_new 2035 E -0.00 cyc 0  0 EUR/yr life None of 25.0
   W bess_new_2027 2027 E -0.00 cyc 0  0 EUR/yr life None of 25.0
   W bess_new_2027 2030 E -0.00 cyc 0  0 EUR/yr life None of 25.0
   W bess_new_2027 2035 E -0.00 cyc 0  0 EUR/yr life None of 25.0
   W bess_new_2030 2030 E -0.00 cyc 0  0 EUR/yr life None of 25.0
   W bess_new_2030 2035 E -0.00 cyc 0  0 EUR/yr life None of 25.0
   W bess_new_2035 2035 E -0.00 cyc 0  0 EUR/yr life None of 25.0
   finance life []
== eh_h2_hub_staged completed obj 119132694 -> 119132694
   storage_units:bess_new_2027         -0.000 ->    -0.000
   storage_units:bess_new_2030         -0.000 ->    -0.000
   storage_units:bess_new_2035         -0.000 ->    -0.000
   NPV post tax -9963473.568989836 -> -9964338.101052895 | pre 307936.42000310123 -> 306790.20180127025 {'status': 'done', 'error': None}
   W bess_new_2027 2027 E -0.00 cyc 0  0 EUR/yr life None of 25.0
   W bess_new_2027 2030 E -0.00 cyc 0  0 EUR/yr life None of 25.0
   W bess_new_2027 2035 E -0.00 cyc 0  0 EUR/yr life None of 25.0
   W bess_new_2030 2030 E -0.00 cyc 0  0 EUR/yr life None of 25.0
   W bess_new_2030 2035 E -0.00 cyc 0  0 EUR/yr life None of 25.0
   W bess_new_2035 2035 E -0.00 cyc 0  0 EUR/yr life None of 25.0
   finance life []
== eh_ammonia_staged completed obj 124581903 -> 124581903
   storage_units:bess_new_2027         -0.000 ->    -0.000
   storage_units:bess_new_2030         -0.000 ->    -0.000
   storage_units:bess_new_2035         -0.000 ->    -0.000
   NPV post tax 40124492.88899724 -> 40124259.3985042 | pre 61216768.01517476 -> 61216457.564793445 {'status': 'done', 'error': None}
   W bess_new_2027 2027 E -0.00 cyc 0  0 EUR/yr life None of 25.0
   W bess_new_2027 2030 E -0.00 cyc 0  0 EUR/yr life None of 25.0
   W bess_new_2027 2035 E -0.00 cyc 0  0 EUR/yr life None of 25.0
   W bess_new_2030 2030 E -0.00 cyc 0  0 EUR/yr life None of 25.0
   W bess_new_2030 2035 E -0.00 cyc 0  0 EUR/yr life None of 25.0
   W bess_new_2035 2035 E -0.00 cyc 0  0 EUR/yr life None of 25.0
   finance life [('h2_storage', 12.0)]
== eh_concentrator_staged completed obj 180024568 -> 185374833
   generators:pv_new_2030              40.000 ->    35.099
   generators:pv_new_2035              36.869 ->    26.165
   storage_units:bess_new_2027          1.034 ->    -0.000
   storage_units:bess_new_2030         17.984 ->     5.211
   storage_units:bess_new_2035         -0.000 ->    -0.000
   NPV post tax 38803433.10506792 -> 43259442.70530307 | pre 61315657.85799553 -> 64924871.97892053 {'status': 'done', 'error': None}
   W bess_new_2027 2027 E -0.00 cyc 0  0 EUR/yr life None of 25.0
   W bess_new_2027 2030 E -0.00 cyc 0  0 EUR/yr life None of 25.0
   W bess_new_2027 2035 E -0.00 cyc 0  0 EUR/yr life None of 25.0
   W bess_new_2030 2030 E 20.84 cyc 322  231880 EUR/yr life 10.0 of 25.0
   W bess_new_2030 2035 E 20.84 cyc 310  220558 EUR/yr life 10.3 of 25.0
   W bess_new_2035 2035 E -0.00 cyc 0  0 EUR/yr life None of 25.0
   finance life []
```
