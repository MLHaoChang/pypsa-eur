<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 28 A study that ranked no failure mode shows live rows without saying so

Status: needs-triage
Size: S
Review: GK A, UX
Source: GK A2 (14) review of 25, 2026-12-22
Evidence: read from the code; `copt_endpoint._study_fmea_modes` returns None without rows
Related: 25

## What

When the newest study ranked no failure mode, `/results/fmea_modes` falls back to the live rows. The FMEA tab then shows them with no word that they are not the study's, and does not name the links the study left out. The study's own note does name them.

## Fix and acceptance

- [ ] The tab says that the rows are live and that the study ranked none
- [ ] The links the study left out are named there too
- [ ] A project without a study is unchanged

## Files

`pypsa-gui/backend/services/adequacy/copt_endpoint.py`, `pypsa-gui/frontend/src/pages/results/FmeaTab.tsx`, `pypsa-gui/frontend/src/pages/results/fmeaSourceWords.ts`
