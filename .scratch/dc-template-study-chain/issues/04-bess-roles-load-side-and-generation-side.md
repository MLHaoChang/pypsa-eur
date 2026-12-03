<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 04 BESS roles: load-side and generation-side

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK A + UX
Blocked by: none
Size: M
Wave: W1
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

An `eh_bess_role` attribute (load-side smoothing / ride-through, generation-side shifting / reserve, or both) on the DC template's storage. It sets which constraints apply: load-side units take the smoothing schedule (07), generation-side units take reserve and shifting. The template splits its BESS into two units.

## Acceptance

- Each role's constraints are tested
- A unit with no role is a readiness gap with a fix link
- The split preserves today's results within a tolerance on the default template

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`project_templates/eh_templates.py`, `services/solver/split_storage.py`, `services/solver/operating_reserve.py`, `harness/workflows/profiles/eh_datacenter/input_gate.md`

## Surfaces

- Guided: One sentence per role on the step-1 card
- Expert: Role column in the storage table

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
