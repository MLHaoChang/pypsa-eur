<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Site-location ambient re-derive: running-study check and refusal reasons

Status: ready-for-agent
Type: bug
Model: Sonnet. Review: GK B.
Size: S
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: `06-one-site-location.md` (GK B (98) non-blocking items (a) and (b), carried by GK B (99)).

## What to build

In `services/site_location_apply.rederive_ambient`:

- (a) The re-derive checks only the active context for a running study. `PUT .../dc-load` also checks the project's registry context. Use the same check so a study running on a project that is not the active context also stops the re-derive.
- (b) Every refusal (`DcLoadUpdateError`, `HTTPException`) maps to `skipped` with no reason. Return the reason too (study running, series edited by hand) and show it in the §1 note (`site3d/SiteAnchorField.tsx` `outcomeNote`).

## Acceptance criteria

- [ ] A study running in the project's registry context makes the re-derive `skipped`.
- [ ] The `site_location` response names why an ambient was skipped; the §1 card shows it.
- [ ] Tests in `tests/test_dc_load_rederive.py` for both.
