<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 58 BESS degradation brought into the guided decision study

Status: needs-triage
Model tier: opus
Review: GK A (engine); UX (the note's wording)
Blocked by: 45
Size: M
Source: GK A ruling on #2341 (issue 45): the decision study stays degradation-free in 45
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

Issue 45 applies the battery cycle-life curve (`degradation.GENERIC_LFP`) to every finance case except the guided decision study's. The study's basis is degradation-free: `mvp_basis_no_degradation` (`services/study/library.py`), ledger rows 14–15 `battery_storage_degradation_{calendar,cycling}` marked `not_used_in_mvp1`, and the honesty note `no_degradation` ("Battery degradation is not modelled.", `services/study/report.py`, `frontend/src/utils/decisionVocabulary.ts`). So `engine_adapter.option_case` builds its case with `degradation=None` (one call site, commented). Bring degradation into the study and keep its disclosures true.

## Scope

- Wire ledger rows 14–15 to the curve (calendar fade and the cycling curve), or state why the generic curve stands in for them.
- Replace the `no_degradation` note with a note that names the curve and its source (backend `report.py`, frontend `decisionVocabulary.ts`, the report and case fixtures, `GateFixes.render.test.tsx`), and update the `library.py` help text.
- Drop the `degradation=None` at the `option_case` call site.
- Re-baseline `tests/qa_decision_study.py` (WP0): every changed figure gets a `tests/fixtures/u2_deltas.json` row with a cause. Check the §4.6 identity (NPV = LP saving × AF) at the C5 seam (the energy part's life hand-set to its stated life), exact at master's tolerance. Extend `_with_recorded_deltas` for a list figure (`driver.verdict.drivers`).
- Write a new margin rule. The current one ("centre NPV > 100,000", "the demand-charge low bound below −25,000 and every other bound above +25,000") cannot hold: three rows flip the sign by more than 25,000, and the inverter's high bound is −23,895.
- Add one assertion that the default run reports the binding degradation life and books its replacement.

## Numbers measured on #2341 (bess_1h, GENERIC_LFP, WP0 pack, storage quote 500 EUR/kWh)

- EFC 261 per year; rainflow mean depth 0.999, maximum ≈ 1.0.
- N(1.0) = 6000·(0.8/1.0)^1.5 ≈ 4,293 cycles. Cycle fade 1.22 %/yr plus calendar 0.5 %/yr, so 1.72 %/yr.
- Cycling life 12 years vs the stated 25, so degradation binds. Replacements in 2036 and 2048 (COD 2025, 25-year horizon).
- Figures (WP0 → with degradation): NPV, battery NPV, option NPV, NPV centre 227,029 → 41,129 EUR; IRR 11.27 % → 7.89 %; discounted payback 13.26 → 22.98 years; LCOS (finance engine) 446.09 → 526.09; terminal value 106,850 → 482,502 EUR.
- Tornado, low / high bound (EUR): demand charge −61,423 / 515,482 → −247,323 / 329,582; storage cost 346,398 / 107,661 → 216,268 / −134,009; discount rate 400,707 / 99,405 → 163,096 / −46,842; inverter cost 335,503 / 162,005 → 149,602 / −23,895.
- Verdict class stays `marginal` on bess_1h. Drivers [demand_charge_price] → [demand_charge_price, battery_storage_eur_per_kwh, discount_rate]; the inverter row flips as well, fourth, beyond `findings.py`'s cap of three.

## Acceptance

- The study case carries the degradation report, and its note names the curve; `no_degradation` is gone from the backend, the frontend and the fixtures.
- `tests/qa_decision_study.py` passes with every moved figure recorded and the identity exact at the C5 seam.
- `test_the_study_case_is_degradation_free_while_the_default_curve_would_report` (`tests/test_engine_adapter_case_golden.py`) is replaced by a test that the study case carries the report.

## Comments
