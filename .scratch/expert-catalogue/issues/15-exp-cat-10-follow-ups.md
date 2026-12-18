<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 15 Follow-ups from expert-catalogue 10 (pending engine inputs)

Status: needs-triage
Model: claude-sonnet-5-5
Review: GK B
Blocked by: none
Size: S
Source: GK B (80) review of PR #2267; each item is non-blocking.

## What

1. **Drop notice for a Transformer preset label.** A GUI preset label in a Transformer `type` is dropped on the single edit and, since #2267, in bulk too (`_sanitise_transformer_type`). Neither path tells the person it was dropped. Say so in the answer or the card.
2. **Raw ValueError on a bulk preview.** A bulk preview that re-sends a stored unknown Line `type` (a legacy row) raises PyPSA's own `ValueError` instead of a 422. Check whether master does the same: #2267 adds no code on that path, but this was not run on master. Fix by answering 422 with the validator's text.
3. **Missing bulk test.** Add a bulk-path test that re-sends a stored unknown Line `type` (the single edit has one in `test_engine_input_bounds.py`), for both the names and the rows form and the preview.

## Acceptance

- Each item is done or has its reason recorded here.
