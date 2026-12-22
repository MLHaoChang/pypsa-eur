<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 29 Convert equipment costs to the project's money year

Status: in work, session_01G7qCumUGZ4zL6LJjeS2T5S, branch `claude/money-year-2`; one PR, then a small one with the three follow-ups of #3066; waits for the finance gatekeeper and for #3066
Size: S to M
Review: finance gatekeeper, second pass; the owner sees the table before the merge
Blocked by: #3066 (changes the same place in `routers/results.py`). Merges after REAL-RATE-1, unless it is in review first

**Goal:** A project whose plant is planned in 2030 money gets its finance step, with library costs from 2025 converted and marked.

**Why:** the owner decided on 22 December: convert at the case's own capex escalation, 2 % a year, marked assumed. This replaces the refusal of 16 October 2026 (`_IC_ONE_MONEY` in `routers/results.py`). Decisions MONEY-YEAR-2 and, for the yearly fixed upkeep, MONEY-YEAR-3. MONEY-YEAR-1 of 23 October is another one, about pack labels.

## Conditions

1. Rate: the case's own `capex` escalation. No rate, no figure and the reason; never 0 %.
2. Same method as `_to_base` in `services/finance/business_case.py`; no second one.
3. Every cost whose source is in 2025 money: purchase costs, yearly fixed upkeep (MONEY-YEAR-3) and grid equipment, the hybrid plant's own wind, solar and battery included: they are 2025 values read as 2030 money today.
4. A user's cost is converted only if its money year is recorded. Else it stays and says so.
5. Each converted figure shows its original value, its year, the rate and "assumed".
6. Converted once: a second run changes nothing. Library, project file and pack keep the original value.
7. Before and after for all nine templates: capex, NPV, IRR. Expected on the hybrid plant: EUR 128.35 million plus about 13.4 million. The owner's card named the trial NPV: from EUR 12.9 million to about -1.3 million, before grid equipment. The coordinator takes the table to the owner.

## Tests, each with a mutant that fails it

- 1.0 million in 2025 money at 2 % is 1.104 million in 2030 money.
- No rate: refused, by name. A cost without a money year: unchanged and named.
- Two runs in a row give the same figures.
- A template whose costs already share one money year is byte-identical.

## Files the builder expects to change

`services/results/finance_case.py`, `services/finance/case.py`, `business_case.py` (`_to_base` only), `report.py`, `export_xlsx.py`, `routers/results.py`, `CampusInvestmentSection.tsx`, `results/investment/financeModel.ts`; words in `reference_apply.py`, `flow_service.py`, `models/finance.py`, `eh_ipp.py`. Issue 06 leaves these functions alone until this is on master.
