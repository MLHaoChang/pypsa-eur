<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 04 (C) A grid run made on the Guided study's solve reads out of date in a copy

Status: needs-triage
Area: Save As, scenario, Guided study
Source: review of engine finding E7-05, 2026-12-22

A grid run can read the Guided study's solve (`study_solve.nc`) instead of the project's own. Save As and a scenario do not carry that solve, so the copied run reads out of date and the copy's investment case refuses the equipment. That is safe, and it tells the user, but the copy has to run the grid study again although nothing changed.

**To decide.** Carry the study's solve with the copy and bind the run to it, or say in the message that the study's own solve stays with the original.
