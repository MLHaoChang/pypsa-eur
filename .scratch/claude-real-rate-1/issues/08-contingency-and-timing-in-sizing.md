# 08: The sizing leaves out contingency and construction timing

Status: ready-for-agent (after the owner has read rule A, and after issues 05 and 02)

The finance step adds a contingency and pays part of the first purchase before the start; the sizing does neither. At 17.5 MW this is 0.50 and 0.27 million EUR of the hybrid plant's battery (`table/wear.md`).

Rule A (coordinator, critic agreed with conditions):

1. Mirror the finance step exactly. Contingency on initial and staged purchases only, not on replacements, fixed upkeep or existing assets. Phasing on the first stage only; later stages use `stage_capex_lead_years`.
2. The higher yearly cost must not inflate the replacements.
3. Never write it into the stored asset costs, or the finance step adds it twice.
4. No finance case, or several: a named, editable default, or the words "not included".
5. A changed value makes the sizing out of date.
6. Every solve path alike; before and after for the nine examples.

## Design (22 December)

`services/solver/first_purchase.py` holds the calculation; it is not connected to a solve yet.

- The sizing counts a purchase as its cost in the case's money, paid one year before the start. Finance's extra is one-time: contingency, and payment in other years. `extra_share` is that extra per euro of purchase cost.
- It is spread over the study's operating years (`yearly_share`), not over the asset's life. So replacements and the value at the end carry nothing (rule 2).
- Checked against finance's own cash on `claude/first-investment-money` (7 % nominal, 2 % inflation; contingency 0 to 10 %, one to three payment years, lead 0 to 2 years, price growth 0 to 3 %): equal to 1e-12, for a first and a later stage.
- It needs that branch (E5-24, payment years' money) on master first. Under today's finance rule every example would look 2 % dearer.
- Of the nine examples only the hybrid plant has a contingency (5 %) and two payment years (40/60). Its extra is 7.1 % of the purchase. The others get exactly 0.

Still to do, after E5-24:

1. Add the yearly extra in the cost fill (`fill_periodized_cost_defaults`), for assets the solve sizes, and in `make_rates_real` for the island study. Every solve path and every cost report then sees it; the stored costs never do (rule 3). Not in the back-calculation of upfront costs.
2. A project without finance inputs, or whose contingency is blank: no extra, and the words "contingency not included" beside the sizes (rule 4). The project's own finance block counts, never a business case's.
3. Out-of-date check (rule 5): a new input recipe with contingency, payment shares, lead years, close, start, study years and the `capex` rate, only when the extra is not 0. Recipes 1 to 3 stay as they are. `FINANCE_TAGS` then marks those fields as read by the sizing.
4. An asset that the solve retires before the study ends has fewer years to repay the extra: use the smaller number.
5. Parity test on the hybrid plant, bridge without the contingency and payment rows, before and after for the nine examples (rule 6).
