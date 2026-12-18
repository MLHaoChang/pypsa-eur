<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# One word for "post-tax" and "after tax" through figure_words.json

Status: done
Model: claude-sonnet-5-5
Review: UX + GK B
Blocked by: none
Size: M
Type: task
From: UX (32)'s review of #2077 (AA 28), follow-up, not blocking.

## Problem

The investment figures name the same tax basis two ways. `services/figure_words.json` rules
"Project NPV at the WACC, after tax (unlevered)" and "…, before tax (unlevered)", while the
Investment tab's other headlines (`frontend/src/pages/results/investment/financeModel.ts`
`HEADLINES`) say "Unlevered project IRR, post-tax", "Equity IRR, post-tax" and
"Equity NPV, post-tax (at cost of equity)". Since #2077 the chat's checked `investment-case/2`
answer prints both sets, so one card reads "after tax" and "post-tax" side by side.

## Scope

- Pick one word (owner or UX call) and move the IRR and equity NPV headlines into
  `figure_words.json` beside `project_npv`, read through `figureName(...)` on the tab.
- The checked-answer labels follow through `services.figure_words.name(...)`. A label is part of
  a metric definition, so under AA-V1-CHANGE-1 a changed `investment-case/2` label needs a
  `/3` beside it, unless /2 has not shipped.
- `financeModel.contractLabels.test.ts` and `test_figure_words.py` keep the parity pinned.
- Guided now shows both wordings side by side too (#2158, template-e2e 27): on a no-load plant, section 10
  puts "Project NPV at the WACC, after tax (unlevered)" next to "Unlevered project IRR, post-tax". The IRR
  label is read from `HEADLINES` (pinned by `PlantResult.test.tsx`'s parity test), so the rename here
  reaches Guided with no further change. UX 35 asked for "Project IRR, after tax (unlevered)" and the
  pre-tax variant to match.

## Outcome

"After tax" / "before tax" (UX 35's wording): `project_irr`, `project_irr_pre_tax`, `equity_irr`, `equity_irr_pre_tax`, `equity_npv` joined `figure_words.json`; `HEADLINES` reads them through `figureName`. `/2` had shipped, so `investment-case/3` carries the new labels beside the frozen `/2` (AA-V1-CHANGE-1); the chat's investment request now emits `/3`. Rolling out `/3` is enabled when `/1` or `/2` is listed.
