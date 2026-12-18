<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 10 No cost per tonne of ammonia (or other process product) in any read

Status: done
Model: claude-opus-5-5
Review: GK A + GK B
Blocked by: none
Size: M
Related: 09 (Products tab), `template-e2e/28`.

## Problem

`process_view` gives output, buy-in and lost production per product bus; `lcoh` gives EUR/kg for hydrogen only (the figure the report quotes, `eh_report.py`). Nothing gives EUR/t for ammonia, so the Products tab (09) shows ammonia output with a note that no cost per tonne exists.

## Acceptance criteria

- [x] One backend read gives the cost per tonne of each process product, from the solve's costs; no figure is recomputed in the frontend. Met for ammonia only (the one product with a cost read); see the comment.
- [x] The report and the Products tab show the same figure to the same rounding (a test compares them).
- [ ] Engine-adjacent: GK A and GK B review.

## Comments

### Builder, 2026-12-09: done in #2487 (ammonia only)

`GET /api/results/lcoa` (`routers/product_cost.py`) serves `compute_lcoa`, the report's figure, from the served run; rows name their product bus. Products shows "Cost of ammonia" in the report's `unitPrice` notation (vitest literals equal `ResultsCard.test`'s); `tests/test_gr10_lcoa_route.py` compares the route with `compute_tea`'s `lcoa_eur_per_t`. Residual: only ammonia has a cost read; other process products keep the "no cost per tonne" note. No ammonia card on the Guided headline strip (issue 11's "Ammonia follows issue 10").
