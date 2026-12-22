# E5-23: the battery's export revenue ages like solar and wind, its own fade is left out

Status: ready-for-human
Severity: A (assigned by the coordinator, 22 December)

## Plan (22 December, for the finance reviewer)

**Today.** The case splits the export revenue over the generators by their output and ages each part at that generator's rate (hybrid: solar 0.5 %, wind 0.3 % a year). What the battery earns by moving energy sits inside those parts. The battery's own loss of capacity sets only when its cells are replaced (`finance/degradation.py` says so), never what it earns.

**Rule.**

1. Per hour, the battery's part of the export revenue is `(discharge - charge) × export price`: what it sells less what its charge would have earned.
2. The rest is split over the generators as today, at their rates.
3. The battery's part follows its remaining capacity: the average of the start and the end of each year, back to 100 % in the year after its cells are replaced. The years come from `case.degradation`, which already sets the replacement.

**Hybrid plant, by hand** (present value at 7 % of the export revenue, before tax, contracts left out; script `e5n/bdeg2.py`, not committed):

| | M EUR | change |
|---|---|---|
| today | 207.39 | |
| battery's part no longer at the solar and wind rates | 208.43 | +1.03 |
| and with its own fade (90 % on average) | 205.50 | −2.93 |
| **both** | | **−1.89** |

The battery's part is 2.37 of 16.45 M EUR in the first year: discharge 4.51 less charge 2.14. The coordinator's figures (0.53 and about 1.5) come from solves with and without a battery of another size, so they are not the same measure.

**Changes.**

- `results/value_flows.py`: the battery's hourly part per period and price source, beside `_export_split`. The split itself stays as it is, because it also decides who is paid.
- `results/finance_case.py`: a line `<key>:<battery>` with `degrades_with` the battery, in both paths (split by hour, split by yearly generation).
- `finance/cashflow.py`: `degr()` reads the battery's yearly state from `case.degradation`; `lcos.py` reads the same function, so the storage cost per MWh discharged moves too.
- `case_rules`: `battery_fade`, for cases with a battery that sells.

**Questions for the reviewer, with my proposal.**

1. A stated yearly rate for the battery (`degradation_by_asset`, 0 % in the template): a rate above 0 replaces the curve, 0 lets the curve apply. Never both.
2. A battery whose cycling is not known keeps the stated rate, with a flag.
3. Charge from energy that could not have been sold (connection full, or curtailed) costs nothing. On the shipped plant that never happens. Proposed: value that charge at zero.
4. The battery's variable cost and the savings it brings on the site's own bill stay as they are. For a site that uses its battery behind the meter, the saving is still too high. Proposed: a flag here, the correction as its own ticket.
5. A battery that belongs to someone else: nothing changes for the owner.

**Tests, red first.** Two hours by hand (charge at 20, discharge at 100); year by year over one replacement; a stated rate; a battery without cycling data; another party's battery; generator lines plus battery line equal the old total in the first year before ageing; a plant without a battery is unchanged to the cent.

**Size.** 300 to 450 lines. After #3143.
