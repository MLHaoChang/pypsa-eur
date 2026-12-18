<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 10 The two rate labels are not in the Parameter catalogue

Status: needs-triage
Blocked by: #2489 (adds `RATE_WORDS`)
Source: UX 42's NOT OK @72dac35c on #2489, item 5; UX 43 chose option A (labels in one constant now, catalogue in this follow-up).
Review: GK B (catalogue), then UX.

## Problem

`fieldWords.ts` says no view defines its own label for a catalogued entry (expert-catalogue spec §4.1). The two rates section 7 shows side by side have no catalogue entry for their own owner. `modelNames.generated.json` holds `discount_rate` only per component class ("Discount rate", the asset's own rate), and `wacc_nominal` has none. So #2489 keeps their words in one constant, `pypsa-gui/frontend/src/pages/economics/rateWords.ts` (`RATE_WORDS.lp`, `RATE_WORDS.wacc`).

## What to do

1. Add settings entries to the Parameter catalogue (`pypsa-gui/backend/services/asset_schema/catalogue.py`, `SETTINGS`) for the solver config's `discount_rate` and the finance inputs' `wacc_nominal`, with the plain names "Discount rate for the optimisation (annuity)" and "WACC for the investment case", and regenerate `modelNames.generated.json` (`python smoke/catalogue_model_names.py --write`). Check the search index and the catalogue parity tests.
2. Switch the three call sites from `RATE_WORDS` to `fieldWord(field, owner)`:
   - `pypsa-gui/frontend/src/pages/economics/RatesForm.tsx` (the discount rate's label and aria-label);
   - `pypsa-gui/frontend/src/pages/results/investment/FinanceInputsEditor.tsx` (the WACC `NumField` label);
   - `pypsa-gui/frontend/src/pages/commercial/CommercialShell.tsx` (`financeRows`, the Guided key values).
3. Delete `rateWords.ts` and move its guard (`rateWords.test.ts`) over to the catalogue words.

## What done looks like

Guided and Expert still show the same label for each rate, read from the catalogue, and no view holds either string.
