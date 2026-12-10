<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# A Data centre card in §4 Loads & demand

Status: ready-for-agent
Blocked by: 05a
Type: enhancement
Model: Sonnet. Review: UX.
Size: M (frontend only; the backend is 05a)
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: `../README.md` verdict row 1, stalls S2, S5, S10.

## Problem

The DC inputs are asked in the create form (`frontend/src/pages/hubDesign/cards/DcLoadForm.tsx`) and then disappear into generic components. After create, IT per phase, PUE and critical share are only on the `it_load` properties drawer (`layout/PropertiesPanel.tsx:2117`, `DcSetupFields.tsx:112`), which Guided §4 reaches through a plain "Edit ›" on a load row, and Expert reaches only by clicking the canvas node. The drawer text says "The IT load itself is fixed when the project is created" while it edits the IT load. The staged form says "Phases come from the build plan: change them there"; no screen has that name. Cooling is a fixed load row, not derived. Workload has no help text. The create form shows defaults untagged while the sections tag them "Assumed".

## Acceptance criteria (owner decision DC-COH-D1 (a), 2026-12-10)

- [ ] Guided §4 and Expert §4 show one "Data centre" card: IT load per phase, workload (with plain help), critical share (as %), PUE at design, and the ambient used. Every default is tagged "Assumed" with its source.
- [ ] Cooling shows as derived from IT and PUE ("from PUE"). When the DC 13 S2 cooling plant is on, PUE and cooling are read-only with "Set by the cooling plant in Assets & sizing ›"; the plant fields stay in §5 (S2's UX GO).
- [ ] The create form keeps only the template and the location; backup mode and power architecture leave it with 16, the rest with this card.
- [ ] The words "build plan" and "fixed when the project is created" are gone.
- [ ] Edits go through the patch keys and read route of 05a.
- [ ] Card labels reuse one word map with a parity test (UX rule).
- [ ] Shots in Guided and Expert, light and dark, both templates.

## Likely files

`frontend/src/pages/hubDesign/SectionView.tsx`, `frontend/src/pages/hubDesign/cards/DcLoadForm.tsx`, `frontend/src/components/dc/DcSetupFields.tsx`, `frontend/src/layout/PropertiesPanel.tsx`, `backend/services/dc_load_update.py`.

## Coordinate with

DC 13 S2 (cooling plant UI): no ordering. S2 puts the plant in §5 and disables §4 PUE with "Set by the cooling plant in Assets & sizing ›"; this card reuses that link and that read-only state.