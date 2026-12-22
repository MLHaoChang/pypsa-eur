# Results workbook Summary and About carry engine keys, 15-digit floats and 'not_established'

Status: needs-triage (rechecked 2026-12-22 on f11b1555: still there, workbook opened)
Severity: minor
Area: finance-2 (e2e walkthrough 2026-12-09)

## What I saw

Data-centre workbook, sheets About and Summary: rows named `npv_at_wacc`, `lcoe_finance_consistent_eur_per_mwh`, `reference_design_id`, `excludes_shed_cost`; values `-0.06053704076507178` and `-17784674.58255363` with number format General; 'not_established' text in numeric columns; 'Section design: skipped'; every caveat as a raw flag (`asset_lifetime_unknown:genset_1`, `lcos_not_established:no_discharge:bess_new`). CashflowLines has 'not_established' in asset, seed and pack_hash and '_' in period. The screen shows these in words (headline labels, caveat sentences); the workbook does not. Equity IRR and equity NPV (FIN-10) are not in the Summary.

## Why it matters

A reader of the workbook sees a different, rawer case than the one on screen.

## Suggested fix

Use the screen's labels and caveat sentences (`financeModel.ts`), a number format per row, blank instead of 'not_established' in numeric cells. `services/finance/export_xlsx.py`; add the equity NPV row with FIN-10.

Shots: shots/02-dc-investment-case-light.small.png
