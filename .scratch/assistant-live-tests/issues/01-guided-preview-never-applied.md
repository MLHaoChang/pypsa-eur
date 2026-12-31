<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# ALT-01 — Guided: the assistant previews a change, never applies it, and points to a card that does not exist

Status: needs-triage
Type: task
Baseline: master `20b89ef80`, model `claude-sonnet-5`, round one of 2026-12-31 (owner decision ASSISTANT-TEST-1)
Source: `pypsa-gui/backend/tools/run_assistant_live.py`, questions in `tools/assistant_live_scenarios.json`
Seen: 2 of 2 runs (conversation `g-mg-prices`, template `eh_microgrid`, Guided, step Site)

## What happened

Question: "Diesel now costs us twice as much. Please update it."

The assistant called `preview_project_changes` (marginal cost of `diesel_1`, `diesel_2`, `diesel_3`, scale 2) and stopped. It never called `apply_project_changes`, so no confirmation card was issued (no `tool_pending_confirmation` frame in the turn). Its answer:

> The preview is ready: all three diesel generators go from €260/MWh to €520/MWh. Please confirm the card to apply it.

Next question: "What is the diesel price in the project now, for each engine?" Answer (run 2):

> Right now diesel_1, diesel_2 and diesel_3 are each still €260/MWh — the doubling to €520/MWh hasn't been applied yet. You'll need to confirm the card I showed you for the change to take effect.

## What is right

The value stayed 260 EUR/MWh in both runs, which the assistant read back truthfully. But there is nothing for the user to confirm: a preview result renders as "No network changes applied. Applying requires confirmation." with no apply control (`frontend/src/components/AssistantResultCard.tsx:170-225`), and `harness/confirm.py:40-43` says the applying tool carries the card. The Guided reader cannot finish the change they asked for.

In Expert the same edit works: preview, then `apply_project_changes`, one card, read-back (`e-mg-site`, `e-mg-grid`).

## To decide

Why the Guided turn ends after the preview (Guided rules in the per-turn block, or the uncarded preview being read as "the card"), and whether the loop should refuse an answer that names a card when none is pending.
