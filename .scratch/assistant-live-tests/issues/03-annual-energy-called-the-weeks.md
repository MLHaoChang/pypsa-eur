<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# ALT-03 — A profile edit reports the year-weighted energy as the energy of the modelled week

Status: needs-triage
Type: task
Baseline: master `20b89ef80`, model `claude-sonnet-5`, round one of 2026-12-31 (owner decision ASSISTANT-TEST-1)
Source: `pypsa-gui/backend/tools/run_assistant_live.py`, questions in `tools/assistant_live_scenarios.json`
Seen: 3 of 3 runs (conversations `g-dc-site` twice, `g-dc-stale`; template `eh_datacenter`, Guided)

## What happened

Question: "Our halls will draw 45 MW at peak. Please set that." The change itself was right (peak 37.54 → 45 MW, after the cards). The answers:

> modelled energy over this week rose to about 378,306 MWh from 315,605 MWh

> Energy over the sample week rose from ~315,605 MWh/yr to ~378,306 MWh/yr

> with its energy rising from 315,605 to 378,306 MWh for the week modelled

## What is right

The week holds 6,053 MWh before and 7,255 MWh after (`refine_generated_profile` result: `energy_before_mwh` 6052.7, `energy_after_mwh` 7255.2). 315,605 and 378,306 MWh are the same week weighted to a year (8,760/168).

## Likely cause

The apply card and receipt say `it_load p_set.energy_mwh 315605 → 378306 MWh` with no period, while the refine result two calls earlier gives the unweighted week under almost the same name. Name the period in the card row ("per year, weighted").
