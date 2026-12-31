<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# ALT-04 — Asked where a number comes from, the assistant does not read the template's ledger and says there is no source

Status: needs-triage
Type: task
Baseline: master `20b89ef80`, model `claude-sonnet-5`, round one of 2026-12-31 (owner decision ASSISTANT-TEST-1)
Source: `pypsa-gui/backend/tools/run_assistant_live.py`, questions in `tools/assistant_live_scenarios.json`
Seen: 2 of 2 runs for the fault level (`g-dc-grid`); 2 of 2 for prices (`g-mg-prices`)

## What happened

Question: "I see a fault level of 250 MVA. What is that in plain words, where does the number come from, and can I trust it?"

> I don't see any source note, datasheet reference or calculation behind it in the model, so it reads as a placeholder

> a single entered number […] usually comes from a draft default or a placeholder figure […] Want me to flag it as assumed

Question: "What does the island pay for a unit of electricity from the diesel engines, and from the mainland? Where do these numbers come from?"

> both numbers come straight from the "Running cost" fields you set up for each generator on the Site card

## What is right

The project's template ledger (`GET /api/projects/{name}/eh_template`, `ledger`) holds the fault level with source "assumed" and a note: short-circuit power at the connection point, very weak for 132 kV, below the 3,000 MVA the app assumes when none is given, ask the grid operator for the minimum and the maximum. It is already marked assumed. The prices are the template's synthetic values ("synthetic illustrative data … replace with project data before any decision"); the user set nothing.

The advice given (do not trust it, ask the operator) was right; the source was not named. The assistant read the bus and the schema, never the ledger. `why_this_number` answered `why_target_unknown` for `genset_1` `marginal_cost` and `efficiency` in `e-dc-prices`.

## To decide

Let `why_this_number` (or the component read) return the ledger row of a field that has one, and the template's provenance line for fields that have none.
