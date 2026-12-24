# Issue 02: the nine examples with the end value at the real rate

Built (END-VALUE-1). Each example solved and its investment case run by the app itself (`measure_end_value.py`), on `claude/end-value-real-rate` with battery wear counted. Sizes do not change. Million EUR.

| Example | NPV before tax, old | New | Without end value | NPV after tax, old | New | Without end value |
| --- | --- | --- | --- | --- | --- | --- |
| Hybrid plant | 53.10 | 55.78 | 46.02 | 28.75 | 30.77 | 23.40 |
| Hydrogen hub | 7.99 | 12.38 | -13.63 | -2.08 | 1.24 | -18.39 |
| Concentrator | 64.92 | 68.23 | 50.30 | 43.26 | 45.75 | 32.23 |
| Staged microgrid | 40.17 | 41.48 | 32.82 | 27.18 | 28.17 | 21.64 |
| Microgrid | 3.88 | 4.00 | 2.93 | 2.33 | 2.42 | 1.62 |
| Staged data centre | -7.34 | -6.88 | -10.32 | -6.41 | -6.06 | -8.66 |
| Data centre | -20.55 | -19.65 | -25.20 | -17.78 | -17.11 | -21.30 |
| Staged hydrogen hub | 0.31 | 6.50 | -33.08 | -9.96 | -5.29 | -35.16 |
| Ammonia | 55.51 | 58.11 | 41.20 | 36.07 | 38.03 | 25.28 |

- Measured again on 24 December, with #3213's head and batch 67. Only ammonia moved: it now has the tank that is already there (#3266; before it 61.22, 63.85, 46.94, 40.12, 42.11, 29.35).
- Old: nominal rate, first purchase in money of the first year. New: real rate, the cost raised to money of the last year.
- The figures equal those of the prototype below, which was written apart from the engine.
- The hydrogen hub's NPV after tax changes sign, and without an end value it is far below 0. Its fuel cell will be bought (HUB-FC-1), which moves both hubs again.

## The prototype, 22 December

Measured on `claude/battery-cell-life` (battery wear counted) with `measure_end_value.py`: one solve per example, the same investment case valued twice. Sizes do not change; only the finance step does. Million EUR. "End value" stands in the money of the last year.

| Example | End value now | Option 1 | NPV before tax now | Option 1 | NPV after tax now | Option 1 | Change |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Hybrid plant | 41.16 | 56.71 | 53.10 | 55.78 | 28.75 | 30.77 | +2.02 |
| Hydrogen hub | 59.66 | 71.79 | 7.99 | 12.38 | -2.08 | 1.24 | +3.32 |
| Concentrator | 49.41 | 60.57 | 64.92 | 68.23 | 43.26 | 45.75 | +2.49 |
| Staged microgrid | 24.83 | 29.24 | 40.17 | 41.48 | 27.18 | 28.17 | +0.99 |
| Microgrid | 2.61 | 2.93 | 3.88 | 4.00 | 2.33 | 2.42 | +0.09 |
| Staged data centre | 10.07 | 11.63 | -7.34 | -6.88 | -6.41 | -6.06 | +0.35 |
| Data centre | 12.85 | 15.33 | -20.55 | -19.65 | -17.78 | -17.11 | +0.68 |
| Staged hydrogen hub | 112.85 | 133.76 | 0.31 | 6.50 | -9.96 | -5.29 | +4.67 |
| Ammonia | 48.26 | 57.17 | 61.22 | 63.85 | 40.12 | 42.11 | +1.99 |

- Now (option 2): nominal rate, first purchase in money of the first year.
- Option 1: real rate, the cost raised to money of the last year. Same rate as the sizing.
- The hydrogen hub's NPV after tax changes sign.
- It converts the project's and each asset's own rate, and raises a later purchase from the year it was paid. The examples all state their inflation and are in nominal money, so the rules for real money and for an unstated inflation are not exercised here.
