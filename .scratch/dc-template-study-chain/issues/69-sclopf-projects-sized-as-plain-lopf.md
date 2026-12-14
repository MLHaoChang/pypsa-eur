<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 69 SCLOPF projects are sized as a plain LOPF

Status: needs-triage
Review: GK A
Size: M
Source: follow-up from issue 25, PR #2691 (Skipped)
Confidentiality: SAGC-1 and GC-TEXT-1. Public grid codes and generic engineering only.

## What

A project set to security-constrained solves (`config.sclopf`) is sized by the loop's single full-horizon LOPF; `basis_lines` names the gap. Sizes found without the N-1 constraints can be short once the project solve applies them.

## Acceptance

- The loop either sizes with the project's SCLOPF contingencies or refuses with a named reason; it never silently sizes an SCLOPF project as a plain LOPF.
- A test covers an SCLOPF project in the loop.
