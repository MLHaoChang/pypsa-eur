<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 35 Guided workflow `dc-study-chain`

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK B
Blocked by: 01
Size: M
Wave: W2
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`; owner decision DC-CHAIN-D8
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

The harness workflow (steps 1–8, `done_when` with gate rules) and the profile gates under `profiles/eh_datacenter/` for each stage. Its rules: never change the user's load or goal (as the input gate already says), and fill gaps only from listed sources.

## Acceptance

- Workflow lint and harness tests pass
- Each step's gate rules exist
- The start menu offers it for DC projects only

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`harness/workflows/dc-study-chain.md`, `harness/workflows/profiles/eh_datacenter*/`, the harness gate registry

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
