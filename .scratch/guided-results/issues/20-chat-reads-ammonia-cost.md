<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 20 Chat cannot read the cost per tonne of ammonia

Status: needs-triage
Model: claude-sonnet-5-5
Review: GK B
Blocked by: #2487 merged
Size: S
Source: #2487 (guided-results 10): the new read has no chat tool.

## Problem

`GET /api/results/lcoa` (guided-results 10) serves the cost per tonne of ammonia that the Products view and the Energy Hub report show. Chat has no tool for it: `get_results` lists `lcoh` but not `lcoa`. The route is declared `unbuilt` in `services/not_via_chat.d/claude-gr-18-10-product-cost.json` and held by this issue in route parity.

## Acceptance criteria

- [ ] Chat reads the figure through a typed tool (for example a `lcoa` kind on `get_results`), the same payload as `GET /api/results/lcoa`; the `unbuilt` entry and the held-by-spec declaration are removed.
