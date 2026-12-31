# 02: The terminal value in the finance step uses the nominal rate

Status: ready-for-human

Found with REAL-RATE-1; left out of that PR on purpose (condition A of GK finance). An owner question follows; GK finance checks the options first.

`remaining_life_terms` (`pypsa-gui/backend/services/finance/replacements.py`) values what is left of an asset at the end of the study: its cost, times the annuity at the nominal rate, times the present value of the years left at the nominal rate. The first purchase enters at its cost in base-year money, while the end-of-study cash flow it joins is in nominal money of that year. The sizing now charges the annuity at the real rate, so the two differ.

## Example, not from a model run

An asset costing EUR 1.00 m, life 25 years, study of 20 years (5 years left), 7 % nominal, 2 % inflation (4.90 % real):

| Way | Value in the last year | Worth today at 7 % |
|---|---|---|
| Today: nominal rate, cost in base-year money | EUR 0.352 m | EUR 0.091 m |
| Real rate, cost in money of the last year | EUR 0.453 m | EUR 0.117 m |
| Real rate, cost in base-year money | EUR 0.305 m | EUR 0.079 m |

## Options

1. Real rate, with the cost raised to money of the last year. Same rate as the sizing, and the value is in the same money as the cash flow it joins. The NPV of every template with a terminal value rises.
2. Keep today's way. No figure moves; the terminal value keeps a rate the sizing no longer uses.
3. Real rate, cost in base-year money. Same rate as the sizing, but it adds base-year money to nominal cash, so it is too low.

GK finance (3), 22 December: offer the owner options 1 (recommended) and 2 only. In option 1 a replacement's cost is raised from its purchase year to the last year; a case in real prices gets no uplift; an unstated inflation is named, not taken as 0; an asset's own rate is converted too.

## Figures, 22 December

All nine examples: `table/end_value.md`. Option 1 raises every NPV after tax, by 0.09 to 4.67 million EUR; the hydrogen hub's goes from -2.08 to +1.24.

## Finance's ruling, 22 December (built only after the owner's answer)

Option 1, with the NPV without end value always beside it.

- Start from the cost in the case's money and move it once to the last operating year (`cod_year + analysis_years - 1`) with `in_money_of` from `services/finance/money_year.py`, for first purchases, later stages and replacements alike. Agreed with the money-year session; whoever lands first adds the file.
- Reference test: cost 1, life 25, study 20 gives 0.444 (0.352 today). The 0.453 above raises one year too many.
- The end value is taxed and the book value deducted, as measured.
- Constant real prices are assumed. A price path per technology, for replacements too, is a later issue.

NPV after tax without an end value, million EUR: hybrid plant 23.40, hydrogen hub -18.39, microgrid 1.62, data centre -21.30, staged microgrid 21.64, staged data centre -8.66, staged hub -35.16, ammonia 29.35, concentrator 32.23.

## Owner, 23 December (END-VALUE-1)

"Remaining years at the real rate, in last-study-year prices; the value without any end value always beside it." Built on `claude/end-value-real-rate`; the nine examples are in `table/end_value.md`.
