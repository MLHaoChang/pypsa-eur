<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 23 Bill tab shows a "Total" for a bill the engine calls incomplete

Status: needs-triage
Review: GK B + UX
Blocked by: none
Size: S
Source: plan match 2026-12-22 (`.scratch/plan-match-2026-12-22/README.md`), checked on master f11b1555

## Problem

When a tariff has charges the engine cannot price, a period is only partly covered, or a ratchet has no starting month, the engine returns no total on purpose. The Bill tab adds up the items it has and labels the sum "Total".

## Evidence

- pypsa-gui/backend/services/commercial/tariff_engine.py:896-904 sets `total = None` for unsupported items, partial coverage, a missing ratchet seed and `tariff_incomplete`
- pypsa-gui/frontend/src/pages/results/BillTab.tsx:30-32 sums `per_item_sampled`; nothing in the file reads `total`, `complete` or `flags`
- The tariff preview handles it: pypsa-gui/frontend/src/pages/results/investment/TariffBuilder.tsx:286

## User impact

A user reads a lower bound as the full electricity bill.

## Proposed fix

Read `total`, `complete` and `flags`; when there is no total, say so with the reason, as the tariff preview does.

## Acceptance criteria

- [ ] A period whose `total` is null shows no "Total" figure and names the reason in plain words.
- [ ] A complete bill looks as it does today.
- [ ] A vitest covers each of the four causes.
