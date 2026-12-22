<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# MONEY-YEAR-2 / -3: hand-off, 2026-12-22

Convert costs recorded in another money year to the investment case's `currency_year`, instead of refusing the
case. Issue: `.scratch/integrated-design/issues/29-money-year.md` on `claude/reliability-network-spec`.

## State (second session, 2026-12-22)

- Branch `claude/money-year-2`, stacked on #3066's head `8b8ba0cf`. No PR: open it after #3066 is on master.
- Built: everything under "Design" 1 to 6; of 7 the new refusal codes, `_SOURCES`, `models/finance.py`,
  `CampusInvestmentSection.tsx`, the `money_years` stale label and a new `eh_ipp.py` ledger row (sidecar
  regenerated); of 8 the campus route tests.
- `test_case_money_year.py`: all 30 pass at the first WIP commit and give the hand-applied figures under
  "Measured". Not run since the report, workbook and ledger-row edits.
- `test_investment_case_campus_route.py`: 61 of 61 in a full run on this code, and the needs parity test 4 of 4.
  `test_the_route_and_solve_ppa_price_hand_the_seam_the_same_source` failed once in a `-k` selection with other
  tests running at the same time: the seam was also called with the previous test's finance inputs. It then passed
  alone and in 9 pair runs (6 on this code, 3 on the first WIP commit). Cause not found; a late worker of the
  previous test is a guess.
- Wider run at the first WIP commit, stopped part-way. Passed (48 files): test_bess_degradation, test_business_case_engine, test_business_case_guided, test_business_case_indexation, test_business_case_linked_outputs, test_business_case_options, test_business_case_report_streams, test_business_case_routes, test_campus_ic_replacements, test_chat_explain_investment, test_chat_tools_investment_case, test_dc21_workbook_technology, test_eh_ipp, test_eh_ipp_cases, test_eh_ipp_observed_prices, test_engine_adapter_bill, test_engine_adapter_case_golden, test_engine_adapter_demand, test_engine_adapter_workbook, test_excel_workbook_golden, test_excel_workbook_inert_text, test_excel_workbook_parity, test_excel_workbook_routes, test_finance_baseline, test_finance_baseline_purchase, test_finance_basis_and_lcos, test_finance_case_adapter, test_finance_case_extra_assets, test_finance_case_monthly_items, test_finance_case_staged_adapter, test_finance_case_storage_and_meters, test_finance_case_upfront_parts, test_finance_cashflow, test_finance_contracts_p4, test_finance_counterfactual_purchase, test_finance_counterfactual_shed, test_finance_cpu_reproducible, test_finance_debt, test_finance_engine, test_finance_export_xlsx, test_finance_incentives, test_finance_lcoe_inputs, test_finance_not_in_solve_fingerprint, test_finance_packs, test_finance_replacements, test_finance_staged, test_finance_tax, test_finance_tax_packs.
  No file that finished had a failing test. The other files of that list (finance, workbook, study,
  provenance graph) were not reached.
- `tsc --noEmit` was clean after the frontend edits. No vitest, ruff, prepush or mutants run yet.

## Left to do

1. UX is now UX (66) `session_01G7qCuo5vSsVxFTLKPHe9qg`. UX (65) gave GO on the placement, with changed words. The
   report block, price-basis suffix, stale label, needs codes and Grid connection text are built with the words I
   first sent, so 1 to 4 below still have to be changed. One shared constant per sentence for screen, workbook,
   report and assistant.
   1. Block. Title "Costs converted to 2030 EUR" only when something was converted, else "Costs used as recorded"
      without the lead. Lead: "These costs were recorded in another year's money. The case converts them at its capex
      escalation of 2 % a year. The converted costs are assumed. The sizing used the recorded costs." ("at the default
      capex escalation of 2 % a year" when nobody entered it). Columns Asset, Cost, Recorded (with its unit), Money
      year, In 2030 EUR; figures right-aligned, a unit in each row. Assumed chip where the year is assumed, with "2025,
      taken from its investment cost". Kept lines: "Battery, power part: no money year is recorded", "Wind farm,
      investment: priced in GBP, so it is not converted". Fold after five with "(N more) Show all"; files list all.
   2. Price basis: "nominal basis, 2030 EUR. Costs in 2025 money are converted at 2 % a year."; "Costs in 2020 and 2025
      money are ..." for several years.
   3. Refusals: send UX (66) the three sentences; each opens with the field's label in Commercial & finance and says
      what to enter. The input is called "Currency year": use that word.
   4. Grid connection: "The project's finance inputs state 2030 money, but the library's costs are in 2025 money. This
      study uses them as they are. The investment case converts them at its capex escalation." Muted, no
      `role="alert"`; the last sentence only when the case can convert (nominal, with a capex escalation).
   5. `reference_apply.money_disclosure` (also used by `equipment_table.money_needs`), not built: "2020 EUR price data.
      The sizing reads it as 2025 money, not adjusted for inflation. The investment case converts it if its “Currency
      year” is set."
   6. `flow_service._money_year_items`, not built: "Asset costs use different money years (2020, 2025). The sizing does
      not adjust them for inflation. The investment case converts them if its “Currency year” is set."
   7. `FinanceInputsEditor.tsx:428`, hint of "Currency year", not built: "(the money year of the case; costs recorded in
      another year are converted to it)". `EditCard.tsx:362` ("not adjusted for inflation"): check whether it holds.
   UX (66) wants these answered together: the three refusal sentences; whether a GBP cost is read as EUR (from the code:
   yes, the figure enters the case unchanged, so the line needs a warning "priced in GBP and read as EUR"; UX (65)
   asks to check that one with GK finance); from which year a 2020 price is converted (from the code: from 2020, the
   recorded year, to the Currency year; a gap between Currency year and base year is not converted); the hint of
   "Currency year"; `EditCard.tsx:362`.
   Tests that pin the old words: `test_flow_money_years.py`, `test_library_reference_apply.py`, `test_equipment_table.py`,
   `LibraryReferences.test.tsx`, `EquipmentTableImport.test.tsx`, `EditCard.test.tsx`.
   Shots, crops of at most 800 px: the block with converted and unconverted costs, Guided and Expert, one dark; only
   unconverted; the price basis line; one refusal; the grid connection line.
2. GK finance (2) agreed the `money_years` part, with one addition that is NOT built: the digest must also hold a
   method version, beside each cost's recorded year and currency (`case_money.money_years_digest`). It wants the full
   head sha when CI is green.
3. Tests still to write:
   - the report block and workbook rows (`report._money_conversion_block`, `export_xlsx._money_conversion_rows`),
     the price-basis suffix, `upfront_per_unit_as_passed` of a converted extra;
   - the frontend `moneyConversion` and `MoneyConversionBlock`, and `chapters.test.ts:150`,
     `InvestmentCaseView.test.tsx:562`, which pin the old refusal;
   - stored results: in `test_ipp_finance_staleness_e2e.py`, run the case, the business case and the sensitivities
     with `case_money.money_years_digest` patched to None (a key from before), undo the patch, then all three read out
     of date and the case names `money_years`;
   - the readers of condition 5 on converted parts (contingency, tax, incentives, LCOS, terminal value, sensitivity);
   - the ledger row's 2025 equals the pack stamp's year (it is typed text);
   - a decision study's case has no conversion. From reading: `compile.currency_year_of` refuses mixed years and the
     fork's stamps come from the same ledger rows, so none should be newly refused; not run.
4. `test_finance_case_extra_assets.py:554` asserts the words "refuses" and no "converted" for an extra without
   `money_year`; expected to hold with the new text, not run.
5. Then: mutants, release note, prepush, the IPP with a grid study (cost unmeasured), the owner's before and after
   table to the coordinator (nothing merges before the owner's word), the PR, the small follow-up PR.

## Choices made while building

- Costs without a recorded year are named only when the case has something else to say (`worth_naming`), so a case of
  typed costs keeps its report.
- A composite asset's upkeep follows its parts, also when a person typed the share.
- With no `currency_year` stated, a campus study's price year goes to the builder, which names it, but not into the
  stored key.

Second pass is now (14) `session_01G7qCukauPd98ULVQMoALzN`: send it the PR number and full head sha when the PR is open.

REAL-RATE-1's session is archived. Its branch `claude/real-rate-1` was at `e6fdf307`, no PR; ask the coordinator for the
successor and tell it REAL-RATE-2 should add its own part through `_ic_assumptions`, as `money_years` does. At `e6fdf307`
it did not touch `routers/results.py`, `finance_case.py` or `finance/case.py`, but GK finance says it adds a solver setting
that must stay out of stored finance keys: expect a conflict around `_ic_assumptions` and `assumptions_digest`.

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

## Design (built, except where "State" says otherwise)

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
