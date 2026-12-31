<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# ALT-08 — Every chat request carries 415 tool declarations; small reads take many requests

Status: needs-triage
Type: task
Baseline: master `20b89ef80`, model `claude-sonnet-5`, round one of 2026-12-31 (owner decision ASSISTANT-TEST-1)
Source: `pypsa-gui/backend/tools/run_assistant_live.py`, questions in `tools/assistant_live_scenarios.json`
Seen: every request of the round (251 requests)

## Measured (free token count, `claude-sonnet-5`, first request of a Guided turn on `eh_datacenter`)

| Part | Input tokens |
|---|---|
| 415 tool declarations | 138,149 |
| System prompt | 6,415 |
| User message with the per-turn blocks | 220 |
| Whole request | 144,784 |

Descriptions are 64 % of the tool text; the median tool is about 680 characters; the largest are `run_eh_study`, `create_component`, `ui_open_panel`, `get_results`. Caching works (cache reads show in the usage of every request after the first), yet reading that prefix again on each request was about two thirds of the round's spend, and a cold start writes all of it.

## Read loops

- Peak and mean of two loads: `get_aggregate_load` spilled the hourly series, then four `read_result` calls (8 requests for one answer, `e-mg-site`).
- `campus_grid_readiness`: the result spilled and was read back in eleven `read_result` calls (96,000 uncached input tokens in one turn, `e-dc-gridcheck`).
- A plan for a second load phase: 20 read calls, 127,000 uncached input tokens and 16,800 output tokens in one turn (`e-dc-growth`).

## To decide

- Send a core set of tools and load the rest when needed (the API's tool search with deferred loading, or the app's own `find_capabilities` path).
- Give the spilling reads a summary by default (peak, mean, energy; the readiness rows as one compact table).
