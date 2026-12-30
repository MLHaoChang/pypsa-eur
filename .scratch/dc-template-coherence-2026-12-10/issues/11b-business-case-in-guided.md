<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Business case from Guided: a revenue model in §7

Status: in-review; partly done (#2769), checked 2026-12-30; left: In Guided, the one Run does not run the business case; the user must go to Expert and start it.
Blocked by: 04
Type: enhancement
Model: Sonnet. Review: GK B + UX.
Size: M
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: `../README.md` verdict row 10; owner decision DC-COH-D5 (a), 2026-12-10; DCBC-SCOPE-1.

## Problem

The business case for a DC project is Expert-only (Results › Investment › Business case). Guided §10 says "Business case: not set › Open in Expert". The template ships presets (`project_templates/business_case_presets/eh_datacenter.json`: GPU cloud, colocation) that Guided never offers.

## Acceptance criteria

- [ ] Guided and Expert §7 offer one choice, "How does the site earn?": GPU cloud, colocation or none. A choice applies the preset through the existing preset route; the prices it sets are tagged "Assumed" and editable there (finance inputs stay in §7, DCBC-SCOPE-1).
- [ ] After one Run (04), Guided §10 shows the business-case headline (NPV and payback, or "not established" naming the missing input), with "Show the business case ›" to the Expert line table.
- [ ] The business case and the investment case are labelled as two bases and never summed (business-case spec).
- [ ] Tests: preset choice → lines stored; headline after a run; none → no tile.
- [ ] Shots of §7 and §10 in Guided and Expert.

## Likely files

`frontend/src/pages/hubDesign/cards/CommercialCard.tsx`, `frontend/src/pages/hubDesign/cards/ResultsCard.tsx`, `frontend/src/pages/results/InvestmentTab.tsx`, `backend/services/business_case/runner.py`.
