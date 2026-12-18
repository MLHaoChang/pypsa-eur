<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 06c Carry dc_hires artefacts in project bundles

Status: needs-triage
Review: GK B
Blocked by: 06-synthetic-sub-second-dc-load.md
Size: S
Source: DC chain 06 skipped follow-up, accepted by GK A at plan review (2026-12-03)
Confidentiality: SAGC-1. Public grid codes and generic engineering only.

## What

The sub-second windows live under `<project>/dc_hires/`, which `routers/projects._BUNDLE_DIRS` does not list, so bundle export/import, Save-As and snapshots drop them. They are regenerable from the recorded seed and inputs (the manifest's digest marks a stale copy), so nothing is lost silently, but a copied project has to regenerate them. Add `dc_hires` to the bundle dirs, and decide whether option forks copy or skip it.

## Acceptance

- Save-As and bundle round-trip keep `dc_hires/`; `load_windows` reads the copy as current when the inputs match
