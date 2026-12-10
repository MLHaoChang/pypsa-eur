<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 09 Specialist packet table: plain words, and the Hand-off header repeats itself on a study

Status: needs-triage
Source: UX review of #2526 (2026-12-10).

- The ranked-snapshots table uses "IBR share", "Inertia MWs (excl. equiv.)", "LF" and capitalised reason chips (MAX IBR SHARE); the status bar says "1 snapshots". Reword for a non-specialist reader, keeping the specialist term in the tooltip.
- On a study, Results › Hand-off shows "Hand-off" as page title, as a one-tab group row and as a heading. Drop the lone group tab or the heading.
