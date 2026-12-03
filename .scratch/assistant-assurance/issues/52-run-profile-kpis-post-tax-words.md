<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Run-profile KPIs still say "Project IRR (post-tax)" / "(pre-tax)"

Status: ready-for-agent
Review: UX + GK B
Blocked by: none
Size: S
Type: task
From: GK B (81)'s review of #2266 (AA 35), follow-up, not blocking.

## Problem

`harness/run_profiles.py` (around lines 615 and 617) labels the run-profile KPIs "Project IRR
(post-tax)" and "Project IRR (pre-tax)". AA 35 made the Investment tab, Guided and the checked
`investment-case/3` answer say "Project IRR, after tax (unlevered)" / "before tax (unlevered)".

## Scope

- Read the two labels from `services/figure_words.json` (`project_irr`, `project_irr_pre_tax`).
- Check whether a checked answer carries them; a changed label then needs a new profile version
  (AA-V1-CHANGE-1).
