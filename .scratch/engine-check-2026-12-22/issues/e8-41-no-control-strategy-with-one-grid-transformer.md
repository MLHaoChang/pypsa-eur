<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-41 (C): no control strategy for a campus with one grid transformer, and the reason is not given

Status: needs-triage

**What is wrong.** The control strategy needs the weakest fault level after the loss of any one element. With one grid transformer, that loss separates the campus, so the weakest level does not exist and the strategy refuses. Its text says only "the strength study did not judge these buses". The strength table does name the transformer.

**Numbers** (`harness/e8_strategy_repeat.py`, hub of the suite's end-to-end test, grid of 2,000 MVA, battery grid-forming):

| Grid transformers | Weakest fault level | Strategy |
|---|---|---|
| 2 | found, effective ratio 26.2 | ready |
| 1 | none, separated by the loss of `GRID-MV-1` | refused |

The suite's own test adds a second transformer for this reason. I did not try the shipped templates.

**Line.** `services/control_strategy.py` `proposal` and `_strength`: `islanding_outages` is in the table and not read.

**Fix.** Name the element: "the loss of GRID-MV-1 separates this bus from the grid; add a second one, or judge the connected case". Whether the connected case may be used is the owner's choice.
