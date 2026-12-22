<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# MONEY-YEAR-2 / -3: hand-off, 2026-12-22

Convert costs recorded in another money year to the investment case's `currency_year`, instead of refusing the
case. Issue: `.scratch/integrated-design/issues/29-money-year.md` on `claude/reliability-network-spec`.

## State

- Branch `claude/money-year-2`, stacked on #3066's head `8b8ba0cf`. Open the PR after #3066 is on master.
- Written: `pypsa-gui/backend/tests/test_case_money_year.py`. It has NOT been run and fails at import: the two
  modules it imports do not exist. No product code is written.
- Nothing below under "Design" is built. File lines are master `05ac647b`.

## Decided

- Owner, MONEY-YEAR-2: every cost sourced in 2025 money, the plant's own wind, solar and battery included.
- Owner, MONEY-YEAR-3: the yearly fixed upkeep (fixed O&M) too. Where it has no recorded year, take the year of the
  same asset's investment cost and mark it assumed.
- The owner knows the hybrid plant's NPV goes from EUR 12.9 m to about -1.3 m before grid equipment. The other eight
  templates must not move. The owner sees the final table before the merge.
- GK finance: GO with conditions (message of 2026-12-22 12:27Z):
  1. fixed O&M takes the overnight stamp's year only when both stamps have the same `source` and neither is typed by
     hand; else unchanged and named. Do not change the stamps. Rate: capex, then `opex` from the base year, once.
  2. convert per part, not per asset; the asset's total stays the sum of its parts.
  3. only a source currency equal to the case's. Stamps without a currency are the EUR pack's.
  4. stored results go out of date for the hybrid plant, its sensitivities and business case; not for the other eight.
  5. contingency, tax depreciation, incentives, LCOS, terminal value, replacements and the sensitivity base all read
     the converted parts; test that no reader takes the raw network cost.
  6. share only the formula of `_to_base` (`services/finance/business_case.py:522`); its calls keep `base` as target.
  7. the report says the battery was sized on the 2025 price. The solve is unchanged.
- No figure, with the reason: no capex rate (`escalation_missing:capex`, never 0 %); `price_basis: real` with different
  years; `currency_year` after the base year (name both years). Only when a conversion is due.
- Case without `currency_year`: nothing converted, today's flag stays, the report names the costs' years.
- Grid equipment is still refused, naming the field, for no price year, no currency or another currency.

## Measured on the solved IPP template (trial calculation, no grid equipment)

| | overnight | with 5 % contingency | project NPV | IRR | equity NPV | LCOE nominal |
|---|---|---|---|---|---|---|
| today | 122,241,220 | 128.35 m | 12,888,498.92 | 7.987 % | -11,189,722.58 | 91.24 |
| purchase costs | 134,964,185 | 141.71 m | 299,157.31 | 7.021 % | -23,689,746.09 | 97.55 |
| and fixed O&M | 134,964,185 | 141.71 m | -1,264,268.07 | 6.910 % | -24,961,370.61 | 98.20 |

`cy` 2025 on the same plant must still give the "today" row. Stamps read on all nine: eight have `currency_year` 2025 and only
2025 stamps; `eh_ipp_hybrid` has 2025 stamps in a 2030 case. Not measured: the IPP after a grid study.

## Design

1. `services/finance/money_year.py`: `in_money_of(v, money_year, to_year, rate)` = v x (1 + rate)^(to - from), the value
   itself when the years agree, None for a None value or rate; `_to_base` calls it. Also the frozen `MoneyConversion`
   (asset, item, amount, currency, money_year, to_year, rate, converted, note, period). Notes the tests use:
   `year_from_investment`, `no_money_year`, `no_currency`, `other_currency`, `no_case_year`.
2. `services/results/case_money.py`: `to_case_money(n, owned, assets, templates, counterfactual, fin, base_year)`
   returning `.assets`, `.templates`, `.counterfactual`, `.conversions`; the same for an `ExtraOwnerAsset`;
   `money_years_digest(n, commercial, fin)`. One function decides "due" for both the case and the digest.
   - A part's stamp field is `overnight_cost`, or the composite column (`inv_power_overnight`, ...). Skip hand-typed stamps
     (`reference_apply._hand_typed`) and zero amounts.
   - No stamp currency: EUR when `source` starts with `generic_defaults@`, else unknown (`no_currency`).
   - Fixed O&M lines: `source == "asset"`, `source_id == "fom:<class>:<name>"`. Convert them in the counterfactual too, or
     a kept asset leaves a false difference. A composite asset's O&M follows its parts, weighted by fom_share x cost.
     Loop over all owned assets, not only the invested ones.
3. `services/results/finance_case.py::_build_finance_case` calls it once after the templates and assets are built, before
   `FinanceCase(...)` and before `apply_degradation`. Extras: convert right after `base_year` is known and rebuild
   `extra_finance` from them.
4. `services/finance/case.py`: `ExtraOwnerAsset.money_year: int | None = None` (None again once converted) and
   `FinanceCase.money_conversions: tuple = ()`. In `_canon` leave out both when empty; hash CONVERTED records only, so a
   project with hand-typed costs keeps its case hash (the business case compares it).
5. `routers/results.py`: `_ic_money_year_problem` keeps the missing and currency refusals and needs a whole-year price
   year; with a stated `currency_year` other years pass and set `money_year` on the extra. `_ic_campus_digest` gains the
   price years only when one differs. `_ic_assumptions` passes `money_years=money_years_digest(...)` (read under the lock)
   to `assumptions_digest`, a part only when due, as `energization` is. All keys go through `_ic_assumptions`.
6. Report and workbook: a `money_conversion` block (original, year, rate, converted, "assumed") only when there are
   records; fix the text of `_extra_assets_block` ("the route refuses ...") and `basis_statement`.
7. Words now untrue: `reference_apply.money_disclosure`, `flow_service._money_year_items`, `models/finance.py:259`,
   `CampusInvestmentSection.tsx:187`, `financeModel.ts:1127` and `:729` (add `money_years` to the changed-input words),
   the `eh_ipp.py` ledger rows. New refusal codes go under `finance` in `investmentCaseNeeds.json`, and the new module into
   `_SOURCES` of `test_investment_case_needs_parity.py`. Tell UX (64) first where the change sits.
8. Tests that pin the old refusal: `test_investment_case_campus_route.py:395-450` and `chapters.test.ts:141`,
   `InvestmentCaseView.test.tsx:562`. Change them to the new rule and list them in the PR body.

Still to test: the business case, sensitivities and workbook staleness paths (`test_ipp_finance_staleness_e2e.py`,
`test_business_case_routes.py`), the readers of condition 5, the decision study (`services/study/engine_adapter.py:940` builds a case
on a real basis: make sure no study is newly refused), mutants, a release-note fragment.

Double counting (from reading): first-stage capex is not escalated (`cashflow.py:298`); later stages and replacements escalate
from `base_year`. So converting to `currency_year` counts nothing twice while `currency_year` <= `base_year`.

## Running a case outside pytest

`tests/test_eh_ipp.py` has `_solve` and `_case` (about 9 s). A plain script needs a random `SECRET_KEY`, and `HOME`,
`XDG_DATA_HOME` and `DATABASE_URL=sqlite:///...` pointed at a scratch folder.

## After this PR

- A small PR with #3066's three follow-ups: the sensitivities test (`assumptions_hash != report_hash`), "-report currency 11 m"
  when no currency is recorded (UX: the bare figure, "in the report's currency" in the basis line), and Expert's EUR
  fallback (`fmtHeadline` in `financeModel.ts`).
- REAL-RATE-1 (the sizing solve's 7 % on constant prices) is another builder's PR and changes the same tables: agree the order.

## Order with REAL-RATE-1 (session_01G7qCuiSjTihzdc5boY1Qr3), agreed 2026-12-22

- That PR changes the sizing solve's rate to 4.902 % and goes first, as long as this one is not in review. If this one is
  in review by then, it goes first.
- Its new battery size moves the IPP figures. Then re-measure the pins in `test_case_money_year.py` (12,888,498.92,
  -1,264,268.07, 122,241,220.23 and the IRR) and the table above; do not carry them over. The first PR's "after" is the
  second one's "before".
- Both touch `project_templates/eh_ipp.py`: that PR the discount-rate texts, this one the money-year ledger rows.
- The CO2 path in the ammonia and hydrogen templates is stated in 2020 money and, in the ammonia template's solve, added
  unconverted to the ammonia price (their finding, not checked here). Out of scope: this PR converts asset costs and upkeep only.
