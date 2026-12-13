<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 25 Hydrogen preset notes name the raw refresh_years key

Status: needs-triage
Review: UX
Size: S
Source: UX (49), seen while advising DC COH 19b (2)

## What

The stack-replacement notes in `project_templates/business_case_presets/eh_ammonia_staged.json:43`, `eh_h2_hub.json:51` and `eh_h2_hub_staged.json:51` say "set refresh_years to the stack life in years". Users see the field as "Refresh every (years)" (`businessCaseModel.ts:147`), never the key.

## Acceptance

- The three notes name the field by its label: "set Refresh every (years) to the stack life in years …".
- A guard (e.g. a preset-notes test) refuses raw field keys in preset notes.
