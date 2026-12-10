<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Create-only DC fields: workload, compute, ambient, candidates, layout

Status: needs-triage
Type: enhancement
Model: Sonnet. Review: GK B + UX.
Size: M
Blocked by: owner decisions D1 and D2 in `../README.md`.
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: `../README.md` feature map; stall S3.

## Problem

After create, these DC fields cannot be changed in any GUI, in either mode (the patch keys in `services/dc_load_update.py:20-27` allow only phases, PUE, critical share, backup, architecture and latitude):
- workload kind and workload mix;
- the compute layer ("Derive IT from compute": its own text says it "changes nothing in the model"; the block is never read by the LP, `models/flex_archetypes.py` ~l.190);
- ambient (mean, seasonal and daily swing);
- the CCGT, SCGT and fuel-cell candidate toggles (`flex_archetypes.py:208-213`; no frontend reference);
- the deployment-unit layout (`models/dc_layout_spec.py:123`).

This breaks "Expert never shows less than Guided" in spirit: neither mode can show or edit them.

## Acceptance criteria

- [ ] Workload and ambient are editable on the DC card (C#05).
- [ ] The candidate toggles are editable in the §5 backup and power card (per D2), each with its assumed cost source.
- [ ] The compute block either feeds the IT load when the user chooses "derive", or is removed from the form (R#05e owns the model-or-remove choice; this issue only removes the create-only dead end).
- [ ] The layout is shown read-only in Expert with its source, until an editor is decided.
- [ ] Each edit goes through the patch route with a refusal that names the field label.

## Likely files

`backend/services/dc_load_update.py`, `backend/models/flex_archetypes.py`, `frontend/src/pages/hubDesign/cards/DcLoadForm.tsx`, `frontend/src/components/dc/DcSetupFields.tsx`.