<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-13e: the FMEA worksheet and the site card show the Links a refused outage basis left out

Status: needs-triage
Type: implementation
Priority: P3
Group: R5
Blocked by: 13c
Gated: yes
Review: UX
Source: GK A (63) plan GO on LG-13c, condition G4 (2026-12-19).

## Problem

LG-13c stops the class-B contingency sweep from building a forced-outage row for a Link whose outage-rate basis is EAF, EUOF or EFOR. The backend names each such Link:

- the sweep record (`GET /results/fmea_sweep`) carries `basis_refused: [{name, basis, reason}]`;
- the FMEA worksheet payload (`/results/fmea_modes`) carries `sweep_basis_refused` (and `study_basis_refused` when the Energy Hub study's rows are served);
- the readiness payload's `outage_units` carries `basis_refused`.

The frontend reads none of these keys. Until it does, the FMEA worksheet (`frontend/src/pages/results/FmeaTab.tsx`) loses the wrong row with no notice. When every Link is refused it shows the empty-state text about missing outage data, which is the wrong fix. The Site card's outage row (`frontend/src/pages/hubDesign/cards/SiteCard.tsx`) counts fewer units and shows no gap. The readiness checklist item `eh_outage_basis_refused`, the Energy Hub study report note and the chat setup suggestions (`outage_basis`) do name the Link meanwhile.

## Acceptance (draft)

- The worksheet shows each refused Link with its basis and the reason text from the payload, beside the rows, and never the "no outage data" empty state when the only Links were refused.
- The Site card's outage row shows the refused units as a gap whose fix is the outage-rate basis field, separate from the units without outage data.
- No new wording in the frontend: the reason comes from the payload.
