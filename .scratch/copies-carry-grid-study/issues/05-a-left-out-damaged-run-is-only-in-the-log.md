<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 05 (C) A copy does not say that a damaged grid run was left out

Status: needs-triage
Area: Save As, scenario
Source: review of engine finding E7-05, 2026-12-22

When the record of a grid run cannot be read, Save As and a scenario leave that run out and copy the rest. Only the server log says so. UX asks for a sentence; the app gatekeeper finds that none is needed.

UX's words: "The grid study's results were not copied, because their record is damaged. The campus file was copied: run the grid study in the copy."
