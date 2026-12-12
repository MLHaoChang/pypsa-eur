<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Data-centre wording sweep

Status: ready-for-agent
Type: enhancement
Model: Sonnet. Review: UX.
Size: S
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: `../README.md` verdict row 9; stalls S1, S9, S13, S15.

## Problem

- Grid checks on a DC: "Dips and restarts: 0 process units · Lost to grid dips: 0 t/yr … Restart after islanding, lost per event: 0 t" (process-plant words).
- Intent comparison: "A. Replace diesel / B. Keep diesel + MV smoothing BESS" on a gas genset fleet (`api/intentComparison.ts:8-11`).
- Readiness lists TRGC-numbered criteria while the grid code is EU RfG/DCC.
- "PQ" means power quality (`study_chain/pq_check.py`) and P-Q capability (`IntentComparisonSection.tsx:44`).
- "Bundle" means the stress bundle, the scenario bundle ("Three futures") and the hand-off bundle.
- Stage ids and titles: workflow `time-base`, `plan`, `operate`, `reliability` vs records `time_base`, `planning`, `dispatch`, `ram` with "Capacity planning", "Resilient dispatch", "Reliability (RAM)" (`study_chain/record.py:49-92`, `harness/workflows/dc-study-chain.md:20-31`).
- "Data-centre study" vs "Data Center Energy Hub"; the template description's campus size differs from the IT default and from the §4 peak, with no explanation.
- PUE: four labels. Critical share: "Critical share (%)" vs "Critical load share".
- Outage rate in scientific notation ("…e-06 p.u."); "Pickup blocks 5,5,5,…" as a raw list (over 20 entries on the staged template); "Calculation steps: Default 30" and the §8 "Also set" fields (rate-of-change window, grid-forming margin) without help.
- The tour reads "1/9" over a 10-section rail; "Next: Goal" beside "Continue anyway: Loads & demand".

## Acceptance criteria

- [ ] DC projects use DC words in grid checks (IT load, not process units or tonnes).
- [ ] The intent comparison names the template's own fuel.
- [ ] Readiness rows show only the selected grid code's references.
- [ ] One word per concept (UX rule #1804) for PQ, bundle, PUE, critical share and stage names, with a parity test where a word map exists.
- [ ] The template description, the IT default and the §4 peak agree or the difference is explained in one line.
- [ ] Numbers print in fixed notation with units; long lists fold after 5 (UX rule #1332); each §8 "Also set" field and "Calculation steps" has one line of help.
- [ ] Shots of each changed text.

## Likely files

`frontend/src/api/intentComparison.ts`, `backend/services/adequacy/grid_readiness.py`, `backend/services/study_chain/record.py`, `backend/harness/workflows/dc-study-chain.md`, `project_templates/eh_templates.py`, `frontend/src/pages/hubDesign/` cards and tour.

## Comments

- Status sweep 2026-12-12: Partial: wording slices landed (#2600, #2601, #2616, #2617, #2618, #2630, #2646). Left: stage-id agreement, template-description and DC-only grid-check wording.
