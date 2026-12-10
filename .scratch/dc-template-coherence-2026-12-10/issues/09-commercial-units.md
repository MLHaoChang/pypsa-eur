<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Commercial section: one unit for rates, one inflation

Status: ready-for-agent
Type: bug
Model: Sonnet. Review: UX.
Size: S
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: `../README.md` stall S12. Shot: `../shots/dc-07-guided-commercial-light.small.png`.

## Problem

§7 Commercial & parties shows "Discount rate for the optimisation (annuity)" as a percent beside "WACC for the investment case", "Cost of equity" and escalation as fractions. There are two inflation fields, "Inflation rate (%)" and "Inflation" (a fraction), with different values, and a user cannot tell which counts. Depreciation classes show as codes (for example `afa_10`) without words. The single-year template's assumptions list says "finance inputs: the staged campus's: …".

## Acceptance criteria

- [ ] Every rate in §7 is entered and shown in %, in both modes; stored values unchanged.
- [ ] One inflation field, or each says what it applies to.
- [ ] Depreciation classes show a plain name with the code in a Source column.
- [ ] The single-year template's assumption rows name its own finance inputs.
- [ ] Shots of §7, both modes.

## Likely files

`frontend/src/pages/hubDesign/cards/` (§7 card), `frontend/src/pages/Economics*.tsx`, `project_templates/eh_templates.py`.