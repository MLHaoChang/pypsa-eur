<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 24 "Overwrite & Create" keeps the old project's uploads, reports and side files

Status: needs-triage; partly done (#3058), checked 2026-12-30; left: 'Overwrite & Create' no longer keeps the old chat, but still keeps the old project's uploads, reports and layout.
Review: GK B + Security
Blocked by: none
Size: S
Source: gatekeeper review of PR #3058 (2026-12-22), by reading; not reproduced yet

## Problem

"Overwrite & Create" resets the network and then saves it with `force` over an
existing project. The network belongs to no project at that point, so
`_carry_sidecars_on_move` (`pypsa-gui/backend/routers/projects.py`) does nothing,
and the old project's `uploads/`, `reports/`, `layout.json` and other side files
stay in the folder of the new project. PR #3058 removes the chat history only.

## Done when

A forced save by an unbound network leaves none of the overwritten project's
files behind, except those the save itself writes, with a test. A plain save
after a network import (no `force`) keeps the project's own files.
