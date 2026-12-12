<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 19b The data-centre preset leaves five cost cells empty

Status: needs-triage
Blocked by: none
Owner decisions: DCBC-REV-PRICE-1 (the user types only the revenue prices), DCBC-SCOPE-1; the owner's answer to the 19 scope question (option 1: split this out of 19).
Source: issue 19 AC3, split off after #2634 (2026-12-12).

## Problem

Issue 19 AC3 says the preset fills the quantities, the cost lines and kW per GPU, so that the user types only the revenue prices. After #2634 the GPU-cloud preset (`eh_datacenter.gpu_cloud`) fills kW per GPU and the cost lines that have a defaults-pack row. It still leaves five cells empty:

- the Facility, shell and M&E quantity (MW);
- the IT hardware quantity (units);
- the IT hardware price;
- the Staff price;
- the Network and bandwidth price.

A user who applies the preset therefore sees "Fix the N refusals above to run" until those five cells are typed by hand. The full-mode journey types DEMO values into them only while they are empty (`DEMO.empty` in `template-journeys.mjs`), so it reaches an NPV either way and keeps passing once this issue fills them.

## Acceptance criteria

- [ ] The two quantities come from the project, not a typed value: the Facility MW is linked to the site's IT load, and the IT-hardware count to that load divided by kW per GPU (or another link GK B approves). The link is recorded as the line's quantity source and recomputes when the load or kW per GPU changes.
- [ ] The three prices are filled from defaults-pack rows. Each row carries its source and year (public sources only, e.g. the SAGC (May 2026) or a public datasheet or price list) and a range, and reads as Assumed on the line, as the existing pack rows do.
- [ ] The P2 rule holds for the new cells: a stated value stays and an empty or assumed one takes the preset's. The shared case table (`frontend/src/test/fixtures/keepStatedCases.json`) gains a case for a linked quantity.
- [ ] On a fresh DC hub, applying the GPU-cloud preset and typing only the GPU-hours price gives a project NPV with no refusals. The journey's `DEMO.empty` cells are no longer typed (the journey asserts they are filled), and its negative control still fails as intended.

## Notes

- This touches the business-case engine (linked quantities) and the defaults pack, so it needs a GK B plan GO before building (steward: gatekeeper checkpoints), and a UX note if the line shows the link.
- Confidentiality (SAGC-1): cite only public sources in the pack rows, tests and PR text.

## Likely files

`pypsa-gui/backend/project_templates/business_case_presets/eh_datacenter.json`, `pypsa-gui/backend/services/business_case/presets.py`, `pypsa-gui/backend/services/business_case/preset_apply.py`, the defaults pack, `pypsa-gui/frontend/src/pages/results/investment/businessCaseModel.ts`, `pypsa-gui/frontend/scripts/template-journeys.mjs`.
