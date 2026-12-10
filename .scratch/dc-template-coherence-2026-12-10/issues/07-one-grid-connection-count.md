<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# One grid-readiness count, one SCR, one connection-limit row

Status: ready-for-agent
Type: enhancement
Model: Sonnet. Review: GK B + UX.
Size: M
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: `../README.md` verdict row 3, stalls S7, S8, S19; owner decision DC-COH-D3 (a). This issue builds the one count and fixes the figures; 07b moves the panels.

## Problem

- **Three counts.** Guided §3 "n things to look at, n not yet known · n pass after battery/UPS"; Expert Issues "n red flags · n unknown · n assumed"; Results Summary "n of N grid-readiness checks pass · n red flags"; Guided §10 "Grid checks n of n pass". Each counts a different set and none says which.
- **Two SCR numbers.** §3 and Issues: "lowest short-circuit ratio is …" (dynamics gate, unsized inverters); readiness row "Short-circuit ratio at the PoC … Project: …", about ten times larger. Fault level has four labels (`eh_templates.py:2792`, `asset_schema/settings.py:193`, `cardKit.tsx:1076`, `ConnectionLimits.tsx:38`) and two source tags.
- **Connection limit twice.** §3 lists "Connection limit (MW)" (confirmed) and "Energization schedule" (assumed) with the same values; "PoC and transformer losses" and "Import efficiency" are the same input twice.
- **Per-period limit ignored.** On the staged template the Guided sized-design grid line checks the peak against the last period's limit only.
- "Grid strength: data missing … a solve sizes it" offers only "Fix with the assistant".

## Acceptance criteria

- [ ] One readiness count, built once in the backend, with the PCC grid checks as its "after the run" rows (DC-COH-D3 (a)); Guided §3, Issues and Results Summary read it (07b moves the panels).
- [ ] Each SCR figure says what it is (at the PoC vs with the inverters as sized); one label for fault level across files, with one source tag.
- [ ] §3 shows one connection-limit row per period; the energization schedule and import losses are not repeated.
- [ ] The design line checks each period's peak against that period's limit.
- [ ] "Grid strength: data missing" before a solve says it fills after the run, with no dead assistant button when no key is set.
- [ ] Parity test across the three count readers; shots.

## Likely files

`backend/services/adequacy/grid_readiness.py`, `frontend/src/pages/hubDesign/cards/SiteCard.tsx`, `frontend/src/components/gridReadiness/ConnectionLimits.tsx`, `frontend/src/pages/results/SummaryTab.tsx`, `frontend/src/pages/hubDesign/cards/ResultsCard.tsx`.