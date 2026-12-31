<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 11 — The number of peak hours has no field in the solver settings

Status: needs-triage
Rank: C
Blocked by: 07
Likely files: pypsa-gui/frontend/src/pages/SolverSettings.tsx
Type: feature

## What

The reserve margin reads its supply over the peak hours, and `prm_peak_hours` says how many there are. The results name the setting, but the solver settings page has no field for it. Today it can be set only through the assistant (`update_solver_config`) or the API.

## Acceptance

- A field beside the reserve margin, empty by default, which says how many hours the app takes when it is empty.
