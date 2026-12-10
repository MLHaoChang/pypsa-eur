<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 38 Chat tools for the study chain

Status: ready-for-agent
Model: claude-opus-5-5
Model tier: opus
Review: GK B
Blocked by: 01, 35
Size: M
Wave: W4
Source: DC study-chain plan (owner task 2026-12-03), spec `.scratch/dc-template-study-chain/spec.md`
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only; no client, consultant or OEM names, scope text or client figures.

## What

Read tools for the stage records, data gaps, BESS requirements, RBD and FMECA, and mix comparison; run tools per stage behind confirmation cards; capability inventory regenerated.

The data-gap reader serves `GET /api/projects/{name}/study-chain/assumptions` (issue 05); its typed tool lands here.

The study basis's writes (issue 40b) serve `PUT /api/projects/{name}/study-chain/basis/criteria/{cid}` (a per-criterion override with why), `DELETE /api/projects/{name}/study-chain/basis/criteria/{cid}` (back to the template default) and `PUT /api/projects/{name}/study-chain/basis/boundary` (the system boundary); their typed write tools, behind confirmation cards, land here.

## Acceptance

- Harness tool tests
- Refusal texts name real actions (#951)

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/`, `pypsa-gui/frontend/` or `.scratch/`.

`harness/catalogue.py`, `services/chat_tools*`

## Surfaces

- As described under What.

Each PR states the before/after template results when it changes them (MONEY-YR-SEED-1 pattern).
