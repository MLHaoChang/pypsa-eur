# E5-24: the first investment is paid years before the year its price is stated in

Status: ready-for-human
Severity: A (assigned by the coordinator, 22 December)

## Plan (22 December, for the finance reviewer)

**Today.** Costs are stated in the case's year (2030). A later stage and every replacement are moved to the year they are paid with the capex growth rate. The first investment is not: 40 % paid in 2028 and 60 % in 2029, both in 2030 money.

**Rule.** Each instalment × `(1 + capex growth) ^ (year paid − case year)`, as later stages have it.

**Hybrid plant, by hand:** 128.35 M EUR with contingency.

`128.35 × (0.4 × (1 − 1.02⁻²) + 0.6 × (1 − 1.02⁻¹) / 1.07) = 3.40 M EUR` more NPV at 7 %, before tax.

This is the whole plant. The 0.19 and 0.44 M EUR in the assignment are the battery alone.

**Beside MONEY-YEAR-2.** That change moves a cost from its source's year (2025) to the case's year (2030). This one moves it from there to the year it is paid. Together, a 2025 price paid in 2028 grows three years. The owner gets the figures with each alone and with both.

**What follows the paid amount:** tax base, tax credit base, debt, and the cost per MWh. A **typed** debt amount or a fixed grant stays as typed.

**Changes.** `finance/cashflow.py` (capex), then every place that rebuilds the investment as overnight cost × (1 + contingency): `engine.py:232`, `incentives.py:99` and `:307-416`, `lcos.py:106-170`, `study_chain/lifecycle_cost.py:699-718`, and the first purchase in `replacements.py:413-433`, which the end value reads. One helper gives the factor. `case_rules`: `first_investment_money`, for every case with a construction year other than its case year.

**Questions for the reviewer, with my proposal.**

1. No capex growth rate: the investment is not established, with the reason that stages already give. Never 0 % in silence.
2. A price fixed by contract, for example a signed turnkey price, does not move. The case cannot say this today. Proposed: not in this change; the text on the page says the price is taken in the case's year.
3. E5-12 changes the year a stage counts as paid. Proposed: this change first, E5-12 on top, both through the same helper.

**Tests, red first.** Two instalments by hand; growth 0 % unchanged; no rate; tax base and credit base equal to the money paid; a staged plant whose first stage and later stage pay the same real price; typed debt unchanged; all nine templates before and after.

**Size.** 250 to 400 lines. After #3143, as its own PR.
