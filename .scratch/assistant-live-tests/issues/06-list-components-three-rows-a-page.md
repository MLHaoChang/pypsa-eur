<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# ALT-06 — `list_components` returns three rows a page and the assistant answers from the first pages

Status: needs-triage
Type: task
Baseline: master `20b89ef80`, model `claude-sonnet-5`, round one of 2026-12-31 (owner decision ASSISTANT-TEST-1)
Source: `pypsa-gui/backend/tools/run_assistant_live.py`, questions in `tools/assistant_live_scenarios.json`
Seen: 1 of 2 runs each for two answers (`g-dc-results` turn 2, `g-dc-grid` turn 2); same cause

## What happened

Solved `eh_datacenter`, Guided. Question: "How much new battery and new gas engine capacity does it want me to build?"

> There's no buildable gas engine in this project at all, so it can't recommend new gas capacity. […] this design needs no new battery or new gas capacity

Two turns later the same conversation says the capex is "mostly the new gas generator capacity it chose to build".

## What is right

`genset_new` was built at 36.67 MW (candidate up to 40 MW); `bess_new` and `bess_smoothing_new` at 0 MW. The repeat run answered exactly that.

## Cause

`list_components` gave three generators a page. The assistant read offsets 0 and 3 and not 6, where `genset_new` is, and looked at `p_nom`, not `p_nom_opt`. In `g-dc-grid` the same paging produced "the gas engines (genset_1, genset_2, 10 MW each)" for a site with four. Listing seven generators took three requests in every conversation that needed them.

## To decide

A page size that fits a small project in one call (or a compact row: name, carrier, rating, built size, cost), and a `total`/`has_more` the model cannot miss. A results question about built capacity should have one read that returns `p_nom_opt` of every candidate.
