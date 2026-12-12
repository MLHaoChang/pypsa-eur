<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Data centre card backend: patch keys and read route

Status: ready-for-agent
Type: enhancement
Model: Sonnet. Review: GK B.
Size: M
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: `../README.md`, owner decision DC-COH-D1 (a), 2026-12-10. Unblocks 05 (the card) and 12.

## Problem

After create, `services/dc_load_update.py:20-27` accepts only phases, PUE at design, critical share, backup, architecture and site latitude. Workload kind, workload mix and the ambient (mean, seasonal and daily swing) are create-only. No route returns the DC inputs with their source (template default or user), so a card cannot tag them "Assumed".

## Acceptance criteria

- [ ] The DC-load patch accepts workload kind, workload mix and the three ambient fields, validated as at create. A refusal opens with the field label ("Workload: …"), never the key.
- [ ] A read route returns IT per phase, workload, critical share (as a fraction, labelled for display in %), PUE at design and ambient, each with its source (`template default`, `user`) and unit. With the DC 13 cooling plant on, PUE is returned as derived from the plant, with its source.
- [ ] A patch moves the input fingerprint, so results turn "Out of date" (UX (ag)).
- [ ] Chat parity: the existing DC-load chat tool or a fragment pair serves the new keys (harness contract item 2), with a route-parity fragment.
- [ ] Tests: each new key round-trips; a bad value is refused by label; the read route names the source; both templates.

## Likely files

`backend/services/dc_load_update.py`, `backend/routers/` (the dc-load route), `backend/models/flex_archetypes.py`, `backend/tests/test_dc_load_update*.py`, `backend/smoke/assistant_route_parity_declarations.d/`.

## Comments

- Status sweep 2026-12-12: Partial: cooling-plant patch and read route landed (#2563). Left: workload kind, workload mix and ambient patch keys.
