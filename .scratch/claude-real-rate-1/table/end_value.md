# Issue 02: the nine examples with both end values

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
- Prototype only: the engine is unchanged. It converts the project's and each asset's own rate, and raises a later purchase from the year it was paid. The examples all state their inflation and are in nominal money, so the rules for real money and for an unstated inflation are not exercised here.
