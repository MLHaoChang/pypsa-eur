<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E6-13 — A transformer drawn as a link can be paid for twice without the warning

Status: needs-triage
Rank: B
Area: E6

## What is wrong

The investment case adds the campus study's transformer to the owner's cost. When the network already has a costed transformer it warns "may duplicate". The warning looks for the components Transformer and Line only. The campus study makes its transformers from Links alone, and all templates draw them as Links. So the warning never appears for the transformer that is counted twice.

## Reproduction

`repro/e6/e6_13_double_count.py` (how to run is in its first lines). A 10 MW site transformer with 1.0 million EUR entered on it, plus the study's transformer at 1.8 million EUR:

| Drawn as | Counted, million EUR | Warning |
|---|---|---|
| Link | 1.0 + 1.8 | **none** |
| Transformer | 1.0 + 1.8 | yes |

By hand one of the two is right, never the sum. The shipped templates enter 0 for these links, so their totals are right until a user types a cost.

Second route: `_extra_assets` tests `c in ("Transformer", "Line")`; `draft_campus` fills `transformers` in its loop over `n.links`.

## Who sees it

Investment case: owner's cost and everything after it.

## Line at fault

`pypsa-gui/backend/services/results/finance_case.py` 2383 (`network_lines`).

## Fix

Match by origin: each study asset knows the campus element it stands for, and that element's `pypsa_name`. Warn, naming both, when that network element carries a cost.

## Test

The Link case above carries `extra_asset_may_double_count`. It fails today, so it stays out of the suite.
