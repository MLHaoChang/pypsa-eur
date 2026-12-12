<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Loop verdicts name an engine key instead of the field's label

Status: needs-triage
Model: claude-opus-5-5
Review: UX
Blocked by: none
Size: S
Type: task
Source: UX (47) follow-up on #2671 (te 59 item 2), 2026-12-12; predates that PR

## What to build

The margin and coupling loop verdicts tell the user to "set reserve_margin = v and re-solve" (or `ens_cap_permyriad`). That is the engine key, not what the user sees. Name the solver-settings field by its label, and show the value in that field's unit.

## Acceptance criteria

- [ ] Every verdict, chip and restore sentence that names a lever uses the field's label and unit.
- [ ] A test pins that no verdict text contains `reserve_margin` or `ens_cap_permyriad`.
