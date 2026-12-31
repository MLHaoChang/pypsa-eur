<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# ALT-07 — The demand-growth setting is found in one run and declared missing in the other

Status: needs-triage
Type: task
Baseline: master `20b89ef80`, model `claude-sonnet-5`, round one of 2026-12-31 (owner decision ASSISTANT-TEST-1)
Source: `pypsa-gui/backend/tools/run_assistant_live.py`, questions in `tools/assistant_live_scenarios.json`
Seen: 1 of 2 runs (conversation `g-mg-growth`, Guided); the study-years answer 2 of 2

## What happened

Question: "Which growth value fits an island where demand rose about 3 % a year lately? Please enter it."

Run 1:

> I looked, and there isn't a single "demand growth %" box I can fill in here

and nothing was entered. Run 2 set `load_growth_pct_per_year` (electrical, 3 % per year, base year 2030) through `update_solver_config`, with a card and a read-back.

In both runs `find_parameter` returned no entry for "demand growth rate". Run 2 then asked for "load growth" and "growth", which found the setting. (Corrected on 31 December: an earlier text said those two found nothing.) `get_feature_guide` has no entry for it.

Question: "Since the study already runs for 30 years up to 2060 … Which years does it cover?" Both runs corrected the 30 years, then said the model covers 2030 only.

## What is right

The setting exists. The template's ledger gives the case years: one representative week of 2030, repeated for the 15 operating years 2030 to 2044.

## To decide

Let `find_parameter` find the setting by "demand growth rate" (PR #3634) and add it to the feature guide; let the horizon question reach the ledger's "single-year horizon" row.
