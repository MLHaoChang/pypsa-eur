<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# "Target equity IRR (post-tax)" still says post-tax

Status: ready-for-agent
Review: UX
Blocked by: none
Size: S
Type: task
From: UX (39)'s review of #2266 (AA 35), follow-up.

## Problem

AA 35 made the Investment tab, Guided and the checked `investment-case/3` answer say "after tax".
The PPA target label still says "Target equity IRR (post-tax)": `harness/run_ppa.py` `IRR_WORDS`,
`harness/edit_card_site.py` (`solve_ppa.target_irr`), `FinanceInputsEditor.tsx` (the field label) and
`tests/test_run_ppa_price.py` pin it.

## Scope

- Read one wording ("Target equity IRR, after tax") from `services/figure_words.json` in all three places.
- If a checked answer carries the label, a changed label needs a new profile version (AA-V1-CHANGE-1).
