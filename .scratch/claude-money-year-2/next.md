<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# MONEY-YEAR-2 / -3: hand-off of the third session, 2026-12-22

Read this first; `handoff.md` keeps the decisions, GK finance's seven conditions, the measured table and the design.
Where the two differ, this one holds. Branch `claude/money-year-2`, stacked on #3066's head `8b8ba0cf`, no PR, no OK.

## Built in this session

- `services/finance/money_text.py` (new): every sentence about these costs, once. The page, the Guided tile, the
  workbook, the printed report (`services/reports/chapters.py`), the assistant and the refusals read it.
- GK finance's fix: `case_money._verdict` reads the currency before the year. A cost in another currency is named with
  the same year, another year, no year, and no case year. A regional pack's stamp without a currency is not read as EUR.
- The warning for another currency (UX (66)'s words) stands under the headline figures, on the Guided investment tile, in
  the workbook, the printed report and the assistant's summary. It is not in the case hash and does not refuse.
- `case_money.METHOD` = 1 is in the `money_years` key, beside each recorded year and currency.
- The three refusals open with the field's label. The checklist shows the sentence in place of "tax rule and financing"
  (`NAMES_FIELD` in `investmentCaseNeeds.ts`).
- Texts of `handoff.md` "Left to do" 1.1 to 1.7. The import sentence promises a conversion only when every cost of the
  table is one the case converts (`COST_FIELDS`); otherwise it keeps the old words.
- Grid connection: `case_converts` is computed when the results are read (`campus_electrical_service._case_converts`), not
  stored: the stored cost basis is a freshness pin, so a new key there would put every grid study out of date.
- `campus_assets_money_year_mismatch` now points to "the case's currency", since another year is no longer refused.

## Tests

- Passed, whole files: test_money_text, test_investment_case_needs_parity, test_flow_money_years,
  test_library_reference_apply, test_equipment_table, test_document_values, test_document_values_commercial,
  test_finance_basis_and_lcos, test_finance_case_extra_assets.
- test_case_money_year: in the last whole run everything passed but the new ledger test, whose mistake was in the test;
  fixed, and it passes alone. It includes the comparison of the whole finance report with the same plant typed in 2030
  money (condition 5, with a grant).
- test_ipp_finance_staleness_e2e: the new test (results from before go out of date, all three readers) passes alone. The
  whole file was cut off by a time limit.
- test_campus_electrical_service: started, not seen to finish. It holds the new `case_converts` assertions.
- Frontend: `tsc` clean; the five changed test files pass (213). After that only the fold button's accessible name and its
  test's pattern changed: not run again. The wider vitest run (investment, chapters, imports) had only the three failures
  that pinned old words, since updated.
- Ruff: `ruff check` on whole old files lists findings that look older than this branch; not compared with the base.

## Left to do

1. UX is now UX (67) `session_01G7qCujmycTjSmrzEcewJDk`, which confirmed the GO: write to it, with your id. UX (66) gave GO on the words and places, with these changes, NOT built yet (in
   `money_text.py` and its tests):
   - Kept line: "Wind farm, investment: priced in GBP, so it is not converted to 2030 money".
   - Refusal c: "Currency year: enter 2030 or earlier. 2031 is after the case's base year, 2030, so the price rise would
     count twice for the costs of “wind farm” and “bess”, which are in 2025 money." One asset: "the cost of “wind farm”,
     which is in 2025 money". Test the one-asset form of a, b and c (only b has one now).
   - The opening words are the form's labels exactly ("Escalation capex", "Price basis", "Currency year": check them).
   - If several refusals apply, each has its own line and the link shows once. `case_money._refuse` raises only the first
     today: collect them, or tell UX that only one is shown at a time.
   - Shots, Guided and Expert: the warning under the NPV for one asset (also dark) and for six; the converted block with a
     cost that is not converted; the checklist with a and with c; the "Currency year" hint.
2. Tests: the files above that were not seen to finish; `chapters.py`, `chat_tools.py` and `investment_calculations.py`
   have no test for the new currency line yet; the list of `scripts/coord/affected-tests.py --base 8b8ba0cf` (753 files, not
   run); the finance, workbook, study and provenance files `handoff.md` names as not reached. The study files also answer
   whether a decision study is newly refused (not run).
3. The route test that failed once under load (`handoff.md`, State): cause not looked for in this session.
4. The owner's before and after table with a grid study, capex and upkeep separately; the other eight templates (by the stamp
   check they have nothing to convert; their cases were not solved). Not started. Nothing merges before the owner's word.
5. Shots for UX (list in `handoff.md`), mutants (`case_money`, `money_text`, `money_year`), release note, `prepush.sh`, the PR
   once #3066 is on master, reviews, then the small PR with #3066's three follow-ups.
6. Order with the interest-rate PR as in `handoff.md`; its session is now `session_01G7qCumEwsdzNh8QZrFyFjR`.
