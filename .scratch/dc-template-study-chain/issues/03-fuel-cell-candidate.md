<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 03 Fuel-cell candidate

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 02 (same pack files; merge after)
Size: M
Wave: W1
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

An extendable fuel cell (SOFC on natural gas by default, PEM on H2 as an alternative) with efficiency, part-load, degradation and stack replacement in finance, as a defaults-pack row and a template candidate.

## Acceptance

- The solve selects or rejects it on cost (test)
- Stack replacement shows in OPEX/CAPEX over the life
- CO2 follows the fuel

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

As 02, plus `services/finance*`

## Surfaces

- Guided and Expert: As 02

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
