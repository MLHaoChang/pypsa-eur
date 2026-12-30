<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Dips and restarts in IT-load words

Status: needs-triage; partly done (#2704), checked 2026-12-30; left: The dips and restart section explains a data centre only when it has no process units; it gives no IT load figures and keeps process-plant words.
Type: enhancement
Model: Opus (gridspine output). Review: GK A + UX.
Size: M
Confidentiality: SAGC-1. Public standards and generic engineering only.
Parent: `10b-dc-wording-followup.md`

The Grid checks "Dips and restarts" section reads in process-plant words on a data-centre project: "process unit(s)", "Lost to grid dips" in t/yr, "Restart after islanding" and "lost per event" in t. A data-centre project should read IT load, in MW or MWh.

The frontend has no project-kind flag (no `isDc`), and template ids are not to be guessed from.

- Backend: add a project-kind field to `dips_restart`, from gridspine `campus_study.restart_campus` output, carried by `backend/services/results/grid_risk_production.py` (~line 128). Plan check with GK A first (gridspine output).
- Frontend: `CampusDipsRestartSection({dips})` (mounted at `pages/CampusElectricalPanel.tsx`) switches its words and units on that field. `DIPS_TITLE` is also imported by `results/GridRiskTab.tsx`.
- Test: a data-centre record reads IT-load words and MW/MWh; a process-plant record is unchanged.
