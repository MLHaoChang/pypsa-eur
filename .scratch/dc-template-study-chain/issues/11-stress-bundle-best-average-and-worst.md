<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 11 Stress bundle: best, average and worst

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A
Blocked by: 10
Size: M
Wave: W1
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`; owner decision DC-CHAIN-D7
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

From the clustered year plus `adequacy/stress.py` parametric scenarios (heatwave, dark still week), build three named members by sample-average or quantile selection on net load and renewable yield. Each member gets a probability and a time base.

## Acceptance

- The members are ordered by net-load severity
- The probabilities sum to 1
- A member is reproducible from its seed
- The template's `adequacy_stress_scenarios.json` gains the bundle defaults

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`services/adequacy/stress.py`, `project_templates/eh_datacenter*/adequacy_stress_scenarios.json`

## Surfaces

- Guided and Expert: Via 12

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
